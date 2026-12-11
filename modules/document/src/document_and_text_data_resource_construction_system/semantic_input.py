"""Build compact LLM inputs from complete first-stage resources.

The complete resource stays local for validation, evidence lookup and final
delivery.  Only an allow-listed metadata envelope plus annotated Markdown is
sent to the model, so block text, document Markdown and table cells are never
sent as three duplicate representations of the same content.
"""
from __future__ import annotations

import copy
import json

FULL_RESOURCE_LIMIT = 30000
BATCH_TEXT_LIMIT = 7000
MAX_SPLIT_DEPTH = 4


def _source_marker(block):
    attributes = block.get('attributes') or {}
    marker = {
        'block_id': block['block_id'],
        'block_type': block.get('block_type', 'text'),
        'page_number': block.get('page_number'),
        'section_path': attributes.get('section_path') or [],
    }
    if attributes.get('fragment'):
        marker['fragment'] = attributes['fragment']
    return marker


def annotated_markdown(blocks):
    """Render source text once while retaining stable evidence identifiers."""
    parts = []
    for block in blocks:
        marker = json.dumps(_source_marker(block), ensure_ascii=False,
                            separators=(',', ':'))
        parts.append(f'<!-- source:{marker} -->\n{block.get("text", "")}')
    return '\n\n'.join(parts)


def model_input(resource):
    """Return the only resource representation that may be sent to an LLM."""
    metadata = resource.get('metadata') or {}
    blocks = resource.get('blocks') or []
    title_count = sum(block.get('block_type') == 'title' for block in blocks)
    table_count = sum(block.get('block_type') == 'table' for block in blocks)
    document = {
        'document_id': metadata.get('document_id'),
        'filename': metadata.get('filename'),
        'document_type': metadata.get('document_category'),
        'business_stage': metadata.get('business_stage'),
    }
    source_blocks = [_source_marker(block) for block in blocks]
    result = {
        'schema_version': 'semantic-input/1.0',
        'document': document,
        # These values are deterministic context supplied by the application;
        # the model must not infer replacements for them.
        'known_attributes': {
            'block_count': len(blocks),
            'section_count': title_count,
            'table_count': table_count,
        },
        'source_blocks': source_blocks,
        'content_markdown': annotated_markdown(blocks),
    }
    if resource.get('batch_context'):
        context = resource['batch_context']
        result['batch_context'] = {
            key: copy.deepcopy(context[key])
            for key in ('is_fragment', 'original_block_count', 'included_block_ids')
            if key in context
        }
    return result


def _model_input_size(resource):
    return len(json.dumps(model_input(resource), ensure_ascii=False,
                          separators=(',', ':')))


def resource_input(package):
    resource = package.to_dict()
    resource.pop('semantic_json', None)
    return resource


def scoped_resource(resource, blocks):
    result = copy.deepcopy(resource)
    result['blocks'] = copy.deepcopy(blocks)
    ids = {b['block_id'] for b in blocks}
    local = {e['entity_id'] for e in resource.get('entities', []) if e.get('evidence', {}).get('block_id') in ids}
    unbound = {e['entity_id'] for e in resource.get('entities', []) if e.get('evidence', {}).get('block_id') in {None, 'unknown'}}
    seed = local | unbound
    relations = [r for r in resource.get('relations', []) if r.get('source_entity_id') in seed or r.get('target_entity_id') in seed]
    linked = seed | {r[key] for r in relations for key in ('source_entity_id', 'target_entity_id')}
    result['entities'] = [copy.deepcopy(e) for e in resource.get('entities', [])
                          if e['entity_id'] in linked or e.get('evidence', {}).get('block_id') in {None, 'unknown'}]
    result['relations'] = copy.deepcopy(relations)
    result['quality_issues'] = [copy.deepcopy(q) for q in resource.get('quality_issues', []) if not q.get('block_id') or q['block_id'] == 'unknown' or q['block_id'] in ids]
    result['markdown'] = '\n\n'.join(('## ' if b['block_type'] == 'title' else '') + b['text'] for b in blocks)
    result['batch_context'] = {
        'is_fragment': True, 'original_block_count': resource.get('batch_context', {}).get('original_block_count', len(resource['blocks'])),
        'included_block_ids': sorted(ids),
        'external_entity_ids': [e['entity_id'] for e in result['entities'] if e['entity_id'] not in local],
        'note': '本批为完整资源的结构化片段；公共元数据保留，Markdown、实体、关系、质量问题按区块范围关联。外部候选实体不得作为本批原文证据。',
    }
    return result


def table_fragment(block, start, end):
    result = copy.deepcopy(block)
    cells = block['attributes']['cells']
    selected = cells[:1] + cells[start:end]
    attrs = result['attributes']
    offset = attrs.get('fragment', {}).get('data_row_start', 1)
    attrs['fragment'] = {'kind': 'table_rows', 'original_block_id': block['block_id'],
                         'data_row_start': offset + start-1, 'data_row_end': offset + end-1,
                         'header_repeated': True}
    attrs['cells'] = selected
    width = max(map(len, selected), default=0)
    rows = ['| ' + ' | '.join(str(c or '').replace('\n', ' ').replace('|', '\\|') for c in row) + ' |' for row in selected]
    rows.insert(1, '| ' + ' | '.join(['---'] * width) + ' |')
    result['text'] = '\n'.join(rows)
    return result


def text_fragment(block, start, end):
    result = copy.deepcopy(block)
    offset = result['attributes'].get('fragment', {}).get('text_start', 0)
    result['text'] = block['text'][start:end]
    result['attributes']['fragment'] = {'kind': 'text', 'original_block_id': block['block_id'],
                                       'text_start': offset+start, 'text_end': offset+end}
    return result


def initial_fragments(block):
    if len(block['text']) <= BATCH_TEXT_LIMIT:
        return [block]
    cells = block.get('attributes', {}).get('cells')
    if block['block_type'] == 'table' and cells and len(cells) > 1:
        chunks, start, cost = [], 1, 0
        for index in range(1, len(cells)):
            row_cost = len(json.dumps(cells[index], ensure_ascii=False))
            if cost and cost + row_cost > BATCH_TEXT_LIMIT:
                chunks.append(table_fragment(block, start, index)); start, cost = index, 0
            cost += row_cost
        chunks.append(table_fragment(block, start, len(cells)))
        return chunks
    fragments, start = [], 0
    while start < len(block['text']):
        end = min(start+BATCH_TEXT_LIMIT, len(block['text']))
        if end < len(block['text']):
            boundary = block['text'].rfind('\n', start + BATCH_TEXT_LIMIT//2, end)
            if boundary >= 0:
                end = boundary+1
        fragments.append(text_fragment(block, start, end)); start = end
    return fragments


def build_resources(resource):
    if _model_input_size(resource) <= FULL_RESOURCE_LIMIT:
        return [resource]
    batches, current, size = [], [], 0
    for block in resource['blocks']:
        for fragment in initial_fragments(block):
            # Size batches by the actual prompt representation, not by local
            # coordinates, parser metadata or duplicated table cells.
            cost = len(annotated_markdown([fragment]))
            chapter_boundary = fragment['block_type'] == 'title' and size >= BATCH_TEXT_LIMIT//2
            if current and (size + cost > BATCH_TEXT_LIMIT or chapter_boundary):
                batches.append(scoped_resource(resource, current)); current, size = [], 0
            current.append(fragment); size += cost
    if current:
        batches.append(scoped_resource(resource, current))
    return batches


def split_resource(resource):
    blocks = resource['blocks']
    if len(blocks) > 1:
        middle = len(blocks)//2
        boundaries = [i for i in range(1, len(blocks)) if blocks[i]['block_type'] == 'title' and len(blocks)/3 <= i <= len(blocks)*2/3]
        if boundaries:
            middle = min(boundaries, key=lambda i: abs(i-middle))
        return [scoped_resource(resource, blocks[:middle]), scoped_resource(resource, blocks[middle:])]
    block = blocks[0]
    cells = block.get('attributes', {}).get('cells')
    if block['block_type'] == 'table' and cells:
        if len(cells) < 3:
            return None  # Do not silently break a single table row/cell.
        middle = 1+(len(cells)-1)//2
        halves = [table_fragment(block, 1, middle), table_fragment(block, middle, len(cells))]
    else:
        if len(block['text']) < 200:
            return None
        middle = len(block['text'])//2
        boundaries = [i+1 for i, c in enumerate(block['text']) if c == '\n' and len(block['text'])/3 <= i <= len(block['text'])*2/3]
        if boundaries:
            middle = min(boundaries, key=lambda i: abs(i-middle))
        halves = [text_fragment(block, 0, middle), text_fragment(block, middle, len(block['text']))]
    return [scoped_resource(resource, [half]) for half in halves]
