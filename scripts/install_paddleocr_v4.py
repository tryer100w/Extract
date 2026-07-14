import os
import subprocess

os.environ.pop('HTTP_PROXY', None)
os.environ.pop('HTTPS_PROXY', None)
os.environ.pop('NO_PROXY', None)

result = subprocess.run(
    [r'.venv\Scripts\pip.exe', 'install', 'paddleocr==2.7.3', '--timeout=300'],
    cwd=r'C:\Users\sesa849613\Desktop\上传\ui-extract-roi-3',
    capture_output=True,
    text=True
)

print("STDOUT:", result.stdout)
print("STDERR:", result.stderr)
print("Return code:", result.returncode)