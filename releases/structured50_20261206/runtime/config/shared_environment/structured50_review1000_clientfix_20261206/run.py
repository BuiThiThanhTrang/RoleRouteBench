"""Explicit opt-in entrypoint for public review readiness; frozen runner reused."""
import argparse
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT))
from scripts import run_shared_environment_sol as llm
from scripts import run_shared_environment as shared
from routing_benchmark.v4.artifacts.schema import sha256_file
from routing_benchmark.v4.structured_review_reason1000 import PROTOCOL, ReviewReadyTableQAAdapter


def main():
    if '--help' in sys.argv:
        return shared.main()
    import yaml
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--config', type=Path, required=True)
    args, _ = parser.parse_known_args()
    config = yaml.safe_load(args.config.read_text(encoding='utf-8'))
    if config.get('completion_review_protocol') != PROTOCOL:
        raise ValueError(f'This entrypoint requires completion_review_protocol={PROTOCOL}')
    from dotenv import load_dotenv
    load_dotenv(PROJECT.parent/'.env')
    load_dotenv(PROJECT/'.env')
    if config.get('router_model_config'):
        from model.model_config import ModelConfig, model_registry
        spec = config['router_model_config']
        model_registry.register_model(spec['name'], ModelConfig(**spec))
        from model.query_manager import query_manager
        query_manager._setup_clients()
        if spec['name'] in query_manager.client_errors:
            raise RuntimeError(query_manager.client_errors[spec['name']])
        if query_manager.clients.get(spec['name']) is None:
            raise RuntimeError("Router API client was not initialized")

    original_factory, original_hashes = shared.live_adapter_for_manifest, shared.source_hashes

    def factory(manifest):
        if manifest.adapter_id != 'structured_data.table_qa.v2.4':
            raise ValueError('Public review readiness requires frozen Structured Data v2.4 packets')
        return ReviewReadyTableQAAdapter()

    def hashes(packet_root):
        result = original_hashes(packet_root)
        for path in (Path(__file__), PROJECT/'routing_benchmark/v4/structured_review_reason1000.py'):
            result[path.relative_to(PROJECT).as_posix()] = sha256_file(path)
        return result

    try:
        shared.live_adapter_for_manifest, shared.source_hashes = factory, hashes
        return shared.main()
    finally:
        shared.live_adapter_for_manifest, shared.source_hashes = original_factory, original_hashes


if __name__ == '__main__':
    main()
