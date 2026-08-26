# PyInstaller one-file backend. Large AI models and bundled browsers stay excluded; Playwright uses system Edge.
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

project = Path(SPEC).parent.parent
hidden = collect_submodules('app')
playwright_datas, playwright_binaries, playwright_hidden = collect_all('playwright')
hidden += playwright_hidden
asr_assets = [(str(project / 'backend' / 'app' / 'asr' / 'assets'), 'app/asr/assets')]
a = Analysis(
    [str(project / 'backend' / 'app' / 'desktop' / 'entry.py')],
    pathex=[str(project / 'backend')],
    binaries=playwright_binaries,
    datas=playwright_datas + asr_assets,
    hiddenimports=hidden,
    excludes=['torch', 'faster_whisper', 'ctranslate2'],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, name='video-transcript-backend', console=True)
