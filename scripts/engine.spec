# Build using Python 3.11 on 64-bit Windows.
from importlib import metadata
from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_dynamic_libs

root = Path(SPECPATH).resolve().parent
packages = ("pillow","pillow-heif","opencv-python-headless","numpy","blake3","send2trash","pywin32","onnxruntime","watchdog")
notices = []
binaries = []
for name in packages:
    dist = metadata.distribution(name)
    for item in dist.files or []:
        rel = str(item).replace("\\","/")
        if ".dist-info/" in rel:
            dst = rel.split(".dist-info/",1)[1]
            if "licen" in dst.lower() or "copying" in dst.lower():
                notices.append((str(dist.locate_file(item)),str(Path("licences")/name/Path(dst).parent)))
        if name == "pillow-heif" and rel.lower().endswith(".dll"):
            binaries.append((str(dist.locate_file(item)),"."))
        if name == "onnxruntime" and rel in ("onnxruntime/LICENSE","onnxruntime/ThirdPartyNotices.txt"):
            notices.append((str(dist.locate_file(item)),"licences/onnxruntime"))
python_licence = Path(sys.base_prefix)/"LICENSE.txt"
notices.append((str(root/"engine"/"read-text.ps1"),"."))
if python_licence.is_file():
    notices.append((str(python_licence),"licences/python"))
hidden = ["send2trash.win.modern","send2trash.win.IFileOperationProgressSink","win32com.shell.shell","win32com.shell.shellcon","pythoncom","pywintypes","pillow_heif","_pillow_heif"]
analysis = Analysis([str(root/"engine"/"worker.py")],pathex=[str(root/"engine")],binaries=binaries,datas=notices,hiddenimports=hidden,
                    excludes=["tkinter","matplotlib","IPython","pytest","scipy","pandas","PyQt5","PySide6","torch","onnx","tokenizers","transformers","sympy"])
# Installed Windows Shell thumbnail providers supply movie posters.
analysis.binaries = [item for item in analysis.binaries if "opencv_videoio_ffmpeg" not in item[0].lower()]
archive = PYZ(analysis.pure)
exe = EXE(archive,analysis.scripts,[],exclude_binaries=True,name="stillroom-engine",console=True,upx=False,icon=str(root/"src-tauri"/"icons"/"icon.ico"))
collection = COLLECT(exe,analysis.binaries,analysis.datas,name="engine",upx=False)
