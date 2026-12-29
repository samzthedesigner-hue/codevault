from app.pdf_export import compile_batches
from pathlib import Path

def test_compiler_splits_into_batches_of_fifty(tmp_path):
    entries=[{"application":"Demo","language":"Python","platform":"github","repository":"demo/app","path":f"src/{i}.py","source_url":"https://example.invalid/file","content":"print('hello')"} for i in range(121)]
    paths=compile_batches(entries,str(tmp_path),50)
    assert len(paths)==3
    assert [Path(p).name for p in paths]==["CodeVault_Source_Archive_001.pdf","CodeVault_Source_Archive_002.pdf","CodeVault_Source_Archive_003.pdf"]
    assert all(Path(p).stat().st_size>0 for p in paths)
