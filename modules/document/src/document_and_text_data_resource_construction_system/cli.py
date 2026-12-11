from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from document_and_text_data_resource_construction_system.classification import DOCUMENT_TYPES
from document_and_text_data_resource_construction_system.pipeline import PipelineOptions, TextResourcePipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="构建文档与文本数据资源包")
    parser.add_argument("input", help="输入文档路径")
    parser.add_argument(
        "--engine", choices=["auto", "markitdown", "fast", "pp-structurev3", "native"], default="auto"
    )
    parser.add_argument("--category", choices=["auto", *DOCUMENT_TYPES], default="auto")
    parser.add_argument(
        "--classification-base-url",
        default=os.environ.get("DOCUMENT_TEXT_DATA_RESOURCE_MODEL_BASE_URL", "https://api.deepseek.com"),
    )
    parser.add_argument(
        "--classification-model",
        default=os.environ.get("DOCUMENT_TEXT_DATA_RESOURCE_MODEL_NAME", "deepseek-flash"),
    )
    parser.add_argument(
        "--classification-api-key-env",
        default="DOCUMENT_TEXT_DATA_RESOURCE_MODEL_API_KEY",
        help="保存分类 API 密钥的环境变量名，避免在命令行中暴露密钥",
    )
    parser.add_argument('--force-reparse', action='store_true', help='绕过解析缓存')
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[2]
    pipeline = TextResourcePipeline(project_root)
    package, run_dir = pipeline.process(
        args.input,
        PipelineOptions(
            engine=args.engine,
            document_category=args.category,
            force_reparse=args.force_reparse,
            classification_base_url=args.classification_base_url,
            classification_model=args.classification_model,
            classification_api_key=os.environ.get(args.classification_api_key_env, ""),
        ),
    )
    print(json.dumps(package.to_dict(), ensure_ascii=False, indent=2))
    print(f"\n输出目录：{run_dir}")


if __name__ == "__main__":
    main()
