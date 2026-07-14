import os
import shutil
from pathlib import Path

root = Path("C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3")
old_base = root / "backend" / "data" / "runtime_data"
new_base = root / "data" / "runtime_data"

moved_count = 0
for old_pdf in old_base.rglob("source.pdf"):
    rel = old_pdf.relative_to(old_base)
    new_pdf = new_base / rel
    
    if not new_pdf.exists():
        new_pdf.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(old_pdf), str(new_pdf))
        moved_count += 1
        print(f"Moved: {old_pdf} -> {new_pdf}")
        
        # Also move the entire job directory
        old_job_dir = old_pdf.parent.parent
        new_job_dir = new_pdf.parent.parent
        if not new_job_dir.exists():
            shutil.move(str(old_job_dir), str(new_job_dir))
            print(f"Moved job dir: {old_job_dir} -> {new_job_dir}")

print(f"\nTotal moved: {moved_count}")
