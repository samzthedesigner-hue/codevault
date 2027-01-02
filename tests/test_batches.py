from app.pdf_export import compile_batches
from pathlib import Path

def test_compiler_splits_into_batches_of_fifty(tmp_path):
    entries=[{"application":"Demo","language":"Python","platform":"github","repository":"demo/app","path":f"src/{i}.py","source_url":"https://example.invalid/file","content":"print('hello')"} for i in range(121)]
    paths=compile_batches(entries,str(tmp_path),50)
    assert len(paths)==3
    assert [Path(p).name for p in paths]==["CodeVault_Source_Archive_001.pdf","CodeVault_Source_Archive_002.pdf","CodeVault_Source_Archive_003.pdf"]
    assert all(Path(p).stat().st_size>0 for p in paths)


def test_notebook_export_extracts_code_cells_only():
    import json
    from app.mirror import extract_notebook_source
    notebook={
        "metadata":{"kernelspec":{"language":"python"}},
        "cells":[
            {"cell_type":"markdown","source":["This is explanatory text."]},
            {"cell_type":"code","source":["print('hello')\\n","value = 42"]},
            {"cell_type":"code","source":"result = value * 2"}
        ]
    }
    language,source=extract_notebook_source(json.dumps(notebook).encode("utf-8"))
    assert language=="Python"
    assert "print('hello')" in source
    assert "result = value * 2" in source
    assert "explanatory text" not in source

def test_pdf_source_filter_excludes_readmes_and_documentation():
    from app.mirror import is_source_candidate
    assert not is_source_candidate("README.md")
    assert not is_source_candidate("docs/guide.rst")
    assert not is_source_candidate("CONTRIBUTING.md")
    assert not is_source_candidate("LICENSE")
    assert is_source_candidate("src/main.py")
    assert is_source_candidate("config/settings.yaml")

def test_huggingface_datasets_are_not_treated_as_source_repositories():
    import asyncio
    import pytest
    from app.mirror import download_source_files
    with pytest.raises(ValueError, match="not source-code repositories"):
        asyncio.run(download_source_files({
            "platform": "huggingface",
            "kind": "dataset",
            "full_name": "example/dataset",
            "url": "https://huggingface.co/datasets/example/dataset",
        }))

def test_pdf_compiler_handles_unicode_and_emoji_without_aborting(tmp_path):
    entry = {
        "application": "Café — résumé 😀",
        "language": "Python",
        "platform": "github",
        "repository": "demo/unicode",
        "path": "src/naïve.py",
        "source_url": "https://example.invalid/naïve.py",
        "content": "# smart quotes: ‘hello’ — café • 😀\\nprint('こんにちは')",
    }
    paths = compile_batches([entry], str(tmp_path), 50)
    assert len(paths) == 1
    assert Path(paths[0]).stat().st_size > 0
