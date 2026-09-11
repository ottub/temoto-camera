"""Create a per-user installation bundle, including dependency license texts."""
import importlib.metadata
import json
import shutil
import zipfile
from pathlib import Path

root=Path(__file__).resolve().parents[1]
dist=root/'dist'
app=dist/'HandCam'
# Qt 6.11 imports Windows' unversioned ICU API. PyInstaller can accidentally
# collect an unrelated ICU 78 DLL from PATH (exports have an _78 suffix).
# Target Windows 11 supplies the correct icuuc.dll in System32.
for filename in ['icuuc.dll','icudt78.dll']:
    (app/'_internal'/filename).unlink(missing_ok=True)
licenses=app/'licenses'
licenses.mkdir(exist_ok=True)
for text in (root/'windows/licenses').glob('*.txt'):
    shutil.copy2(text,licenses/text.name)
dependencies={}
for name in ['PySide6-Essentials','shiboken6','av','zeroconf','ifaddr','pillow','qrcode','colorama']:
    package=importlib.metadata.distribution(name)
    dependencies[name]=package.version
    for entry in package.files or []:
        if any(word in str(entry).lower() for word in ['license','copying','notice']) and package.locate_file(entry).is_file():
            target=licenses/name/str(entry).replace('..','_')
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(package.locate_file(entry),target)
(licenses/'versions.json').write_text(json.dumps(dependencies,indent=2),encoding='utf-8')
for file in ['Install-HandCam.ps1','Install-HandCam.cmd','README.md']:
    shutil.copy2(root/'windows'/file,dist/file)
shutil.copy2(root/'docs'/'生徒向けセットアップ.md',dist/'生徒向けセットアップ.md')
(dist/'docs').mkdir(exist_ok=True)
shutil.copy2(root/'docs'/'windows-validation.md',dist/'docs'/'windows-validation.md')
shutil.copy2(root/'docs/qr-pairing.md',dist/'docs/qr-pairing.md')
with zipfile.ZipFile(dist/'HandCam-Windows-0.2.0.zip','w',zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
    for file in app.rglob('*'):
        if file.is_file():
            archive.write(file,file.relative_to(dist))
    for name in ['Install-HandCam.ps1','Install-HandCam.cmd','README.md','生徒向けセットアップ.md']:
        archive.write(dist/name,name)
    archive.write(dist/'docs/windows-validation.md','docs/windows-validation.md')
    archive.write(dist/'docs/qr-pairing.md','docs/qr-pairing.md')
print(dist/'HandCam-Windows-0.2.0.zip')
