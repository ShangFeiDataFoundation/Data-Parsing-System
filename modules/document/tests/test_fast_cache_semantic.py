import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from document_and_text_data_resource_construction_system.models import DocumentBlock, ParseResult, BoundingBox
from document_and_text_data_resource_construction_system.parsers.fast import FastDocumentParser, text_quality, annotate_structure
from document_and_text_data_resource_construction_system.parsers.native import NativeTextParser
from document_and_text_data_resource_construction_system.pipeline import TextResourcePipeline, PipelineOptions
from document_and_text_data_resource_construction_system.semantic import validate_result, ModelOptions, extract_semantics
from document_and_text_data_resource_construction_system.semantic_taxonomy import empty_graph_nodes, scenario_for_document_type


def semantic_data(document_type, block_id=None, value='C919'):
    nodes = empty_graph_nodes(document_type)
    if block_id:
        nodes[0]['values'] = [{
            'value': value, 'evidence_block_ids': [block_id], 'confidence': .95,
        }]
    return {'document_type': document_type, 'scenario': scenario_for_document_type(document_type),
            'summary': None, 'nodes': nodes, 'edges': []}


class FastCacheTests(unittest.TestCase):
    def test_quality(self):
        self.assertTrue(text_quality('飞机型号 C919，接口要求和试验结论。'))
        self.assertFalse(text_quality('\ufffd'*20 + 'C919'))
        self.assertFalse(text_quality('  \n'))
        self.assertTrue(text_quality('目录 1.范围 ' + '.'*30 + ' 2'))

    def test_html_and_markdown_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'test.html'
            p.write_text('<h1>需求</h1><script>ignore me</script><p>C919</p><table><tr><th>编号</th></tr><tr><td>R1</td></tr></table>', encoding='utf-8')
            result = NativeTextParser().parse(p)
            self.assertEqual([b.block_type for b in result.blocks], ['title', 'text', 'table'])
            self.assertNotIn('ignore me', result.markdown)
            p = Path(tmp) / 'test.md'
            p.write_text('# 需求\n\n| 编号 | 值 |\n| --- | --- |\n| R1 | 5 |', encoding='utf-8')
            result = NativeTextParser().parse(p)
            self.assertEqual([b.block_type for b in result.blocks], ['title', 'table'])

    def test_cache_metadata_force_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / 'request.txt'
            source.write_text('软件需求说明\n1. 功能要求\nC919 shall record status.', encoding='utf-8')
            pipe = TextResourcePipeline(root / 'project')
            classification = {'document_type': '需求规范', 'confidence': .97, 'reason': '需求条款',
                              'evidence': ['软件需求说明'], 'source': 'model', 'model': 'test-model',
                              'input_characters': 36, 'review_status': 'pending_review'}
            model_options = dict(classification_base_url='https://example.org/v1',
                                 classification_model='test-model', classification_api_key='secret')
            with patch.object(pipe.parser, 'parse', wraps=pipe.parser.parse) as parse, \
                    patch('document_and_text_data_resource_construction_system.pipeline.classify_document', return_value=classification):
                first, _ = pipe.process(source, PipelineOptions(**model_options))
                second, _ = pipe.process(source, PipelineOptions(security_level='public', **model_options))
                self.assertEqual(parse.call_count, 1)
                self.assertFalse(first.processing_info['cache_hit'])
                self.assertTrue(second.processing_info['cache_hit'])
                self.assertEqual(second.metadata.security_level, 'public')
                self.assertEqual(second.metadata.document_category, '需求规范')
                self.assertEqual(second.blocks[1].attributes['section_path'], ['1. 功能要求'])
                pipe.process(source, PipelineOptions(engine='fast', **model_options))
                self.assertEqual(parse.call_count, 1)
                pipe.process(source, PipelineOptions(force_reparse=True, **model_options))
                self.assertEqual(parse.call_count, 2)
                manifest = pipe.cache.root / first.processing_info['cache_key'] / 'parse_result.json'
                manifest.write_text('{invalid', encoding='utf-8')
                pipe.process(source, PipelineOptions(**model_options))
                self.assertEqual(parse.call_count, 3)

    def test_mixed_pdf_routes_and_coordinates(self):
        import pymupdf
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'mixed.pdf'
            doc = pymupdf.open()
            doc.new_page().insert_text((40, 50), '1. Requirements\nC919 shall support status recording.')
            page = doc.new_page(); page.draw_rect((20, 20, 100, 100))
            doc.new_page(); doc.save(path); doc.close()
            parser = FastDocumentParser()
            with patch.object(parser, '_recognize', return_value=[('2. Test result', BoundingBox(30, 30, 150, 60), .95)]) as ocr:
                result = parser.parse(path)
            self.assertEqual(ocr.call_count, 1)
            self.assertEqual([r['route'] for r in result.raw_summary['page_routes']], ['native', 'ocr', 'blank'])
            self.assertEqual(result.blocks[-1].page_number, 2)
            self.assertEqual(result.blocks[-1].bbox.x0, 20)

    def test_docx_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'test.docx'
            xml = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>系统要求</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>编号</w:t></w:r></w:p></w:tc></w:tr><w:tr><w:tc><w:p><w:r><w:t>REQ-1</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>'
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('word/document.xml', xml)
            result = NativeTextParser().parse(path)
            self.assertEqual([b.block_type for b in result.blocks], ['title', 'table'])
            self.assertEqual(result.blocks[1].attributes['cells'][1][0], 'REQ-1')

    def test_simple_ocr_table_and_empty_failure(self):
        lines = [(text, BoundingBox(x, y, x+20, y+10), .9) for y,texts in [(10,['编号','结果']), (30,['R1','通过']), (50,['R2','通过'])] for x,text in zip([10,100],texts)]
        parser = FastDocumentParser()
        with patch.object(parser, '_recognize', return_value=lines):
            result = parser.parse(Path('test.png'))
        self.assertEqual(len(result.blocks), 1)
        self.assertEqual(result.blocks[0].block_type, 'table')
        self.assertEqual(result.blocks[0].attributes['cells'][1], ['R1', '通过'])
        with patch.object(parser, '_recognize', return_value=[]):
            with self.assertRaises(Exception):
                parser.parse(Path('empty.png'))

    def test_multiframe_tiff(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'multi.tiff'
            frame = Image.new('RGB', (100, 100), 'white')
            frame.save(p, save_all=True, append_images=[frame])
            parser = FastDocumentParser()
            with patch.object(parser, '_recognize', return_value=[('C919', BoundingBox(10,10,50,30),.9)]) as ocr:
                result = parser.parse(p)
            self.assertEqual(ocr.call_count, 2)
            self.assertEqual([b.page_number for b in result.blocks], [1,2])


class SemanticTests(unittest.TestCase):
    def test_evidence_validation(self):
        data = semantic_data('需求规范', 'p1-b1', 'REQ-1')
        validate_result(data, {'p1-b1'})
        with self.assertRaises(ValueError):
            validate_result(data, {'p2-b2'})

    def test_model_mock_and_key_not_persisted(self):
        import httpx
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); path = root / 'test.txt'; path.write_text('软件需求说明 C919', encoding='utf-8')
            package, _ = TextResourcePipeline(root / 'project').process(
                path, PipelineOptions(document_category='需求规范')
            )
            data = semantic_data('需求规范', package.blocks[0].block_id)
            data['summary'] = '型号需求'
            response = httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(data)}}]})
            with patch('httpx.Client.post', return_value=response):
                result = extract_semantics(package, ModelOptions('https://example.org/v1', 'test-model', 'SECRET-KEY', True))
            self.assertEqual(result['nodes'][0]['values'][0]['value'], 'C919')
            self.assertNotIn('SECRET-KEY', json.dumps(result))
            with self.assertRaises(ValueError):
                extract_semantics(package, ModelOptions('https://example.org/v1', 'test', 'SECRET-KEY', False))

    def test_long_blocks_split_and_invalid_output_fails_without_retry(self):
        import httpx
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); p = root / 'long.txt'; p.write_text('C919 '*8000, encoding='utf-8')
            package, _ = TextResourcePipeline(root / 'project').process(
                p, PipelineOptions(document_category='需求规范')
            )
            calls = []
            def respond(client, url, headers, json):
                prompt = __import__('json').loads(json['messages'][1]['content'])
                calls.append(prompt['content_markdown'].split('\n', 1)[1])
                data = semantic_data('需求规范')
                return httpx.Response(200, json={'choices':[{'message':{'content':__import__('json').dumps(data)}}]})
            with patch('httpx.Client.post', autospec=True, side_effect=respond):
                result = extract_semantics(package, ModelOptions('http://127.0.0.1:8000/v1','model','',True))
            self.assertEqual(sum(map(len, calls)), len(package.blocks[0].text))
            self.assertEqual(result['document_type'], '需求规范')
            self.assertGreater(len(calls),1)
            invalid = httpx.Response(200, json={'choices':[{'message':{'content':'{}'}}]})
            package.blocks = [DocumentBlock('p1-b1',1,'text','C919')]
            with patch('httpx.Client.post', return_value=invalid) as post:
                with self.assertRaises(Exception) as caught:
                    extract_semantics(package, ModelOptions('https://example.org/v1','model','',True))
                self.assertIn('未自动重试', str(caught.exception))
                self.assertEqual(post.call_count,1)


if __name__ == '__main__':
    unittest.main()
