"""Migrate data from SQLite to PostgreSQL."""
import sqlite3
import psycopg2
from pathlib import Path

# SQLite database path
SQLITE_DB_PATH = r"c:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\data\runtime_data\ui_extract_roi.db"

# PostgreSQL connection config
PG_CONFIG = {
    "host": "10.231.52.140",
    "port": 15432,
    "dbname": "FSLSystem_dev",
    "user": "FSL_user",
    "password": "RyxFxkZYQmaC",
    "sslmode": "disable",
}


def migrate_jobs(sqlite_cur, pg_conn):
    """Migrate jobs table."""
    print("\n=== Migrating jobs table ===")

    # Get all jobs from SQLite
    sqlite_cur.execute("SELECT * FROM jobs")
    jobs = sqlite_cur.fetchall()
    print(f"Found {len(jobs)} jobs in SQLite")

    if not jobs:
        print("No jobs to migrate.")
        return 0

    # Get column names
    column_names = [desc[0] for desc in sqlite_cur.description]
    print(f"Columns: {column_names}")

    # Insert into PostgreSQL
    pg_cur = pg_conn.cursor()
    inserted = 0
    skipped = 0

    for job in jobs:
        job_dict = dict(zip(column_names, job))
        job_id = job_dict["job_id"]

        # Check if already exists
        pg_cur.execute("SELECT 1 FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
        if pg_cur.fetchone():
            print(f"  Job {job_id} already exists, skipping")
            skipped += 1
            continue

        # Prepare columns and values
        # Filter columns that exist in PostgreSQL
        pg_columns = [
            "job_id", "employee_id", "source_pdf_name", "source_pdf_path",
            "created_at", "updated_at", "status", "page_count", "pipeline_mode",
            "manifest_path", "slot_summary_path", "component_summary_path",
            "ocr_summary_path", "excel_path", "error_message",
            "preview_dpi", "export_dpi", "project_number", "cabinet_name"
        ]

        cols = []
        vals = []
        placeholders = []
        for col in pg_columns:
            if col in job_dict and job_dict[col] is not None:
                cols.append(col)
                vals.append(job_dict[col])
                placeholders.append("%s")

        if cols:
            sql = f"""
                INSERT INTO cabinet_extra.jobs ({', '.join(cols)})
                VALUES ({', '.join(placeholders)})
            """
            pg_cur.execute(sql, vals)
            inserted += 1
            print(f"  Inserted job: {job_id}")

    pg_conn.commit()
    print(f"\nJobs migration complete: {inserted} inserted, {skipped} skipped")
    return inserted


def migrate_rois(sqlite_cur, pg_conn):
    """Migrate rois table."""
    print("\n=== Migrating rois table ===")

    # Get all rois from SQLite
    sqlite_cur.execute("SELECT * FROM rois")
    rois = sqlite_cur.fetchall()
    print(f"Found {len(rois)} rois in SQLite")

    if not rois:
        print("No rois to migrate.")
        return 0

    # Get column names
    column_names = [desc[0] for desc in sqlite_cur.description]
    print(f"Columns: {column_names}")

    # Insert into PostgreSQL
    pg_cur = pg_conn.cursor()
    inserted = 0
    skipped = 0

    for roi in rois:
        roi_dict = dict(zip(column_names, roi))
        job_id = roi_dict.get("job_id")
        page_index = roi_dict.get("page_index")
        roi_index = roi_dict.get("roi_index")

        # Check if already exists
        pg_cur.execute(
            "SELECT 1 FROM cabinet_extra.rois WHERE job_id = %s AND page_index = %s AND roi_index = %s",
            (job_id, page_index, roi_index)
        )
        if pg_cur.fetchone():
            print(f"  ROI {job_id}/{page_index}/{roi_index} already exists, skipping")
            skipped += 1
            continue

        # Prepare insert - exclude 'id' column (auto-generated in PostgreSQL)
        pg_columns = [
            "job_id", "page_index", "roi_index", "label",
            "x0", "y0", "x1", "y1",
            "preview_w", "preview_h",
            "pdf_x0", "pdf_y0", "pdf_x1", "pdf_y1",
            "artifact_path", "created_at", "updated_at"
        ]

        cols = []
        vals = []
        placeholders = []
        for col in pg_columns:
            if col in roi_dict and roi_dict[col] is not None:
                cols.append(col)
                vals.append(roi_dict[col])
                placeholders.append("%s")

        if cols:
            sql = f"""
                INSERT INTO cabinet_extra.rois ({', '.join(cols)})
                VALUES ({', '.join(placeholders)})
            """
            pg_cur.execute(sql, vals)
            inserted += 1
            print(f"  Inserted ROI: {job_id}/{page_index}/{roi_index}")

    pg_conn.commit()
    print(f"\nROIs migration complete: {inserted} inserted, {skipped} skipped")
    return inserted


def main():
    """Main migration function."""
    print("=" * 60)
    print("SQLite to PostgreSQL Migration")
    print("=" * 60)

    # Check SQLite database exists
    sqlite_path = Path(SQLITE_DB_PATH)
    if not sqlite_path.exists():
        print(f"Error: SQLite database not found at {SQLITE_DB_PATH}")
        return

    print(f"\nSQLite database: {sqlite_path}")

    # Connect to SQLite
    print("\nConnecting to SQLite...")
    sqlite_conn = sqlite3.connect(str(sqlite_path))
    sqlite_cur = sqlite_conn.cursor()

    # Check tables exist
    sqlite_cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = [row[0] for row in sqlite_cur.fetchall()]
    print(f"SQLite tables: {tables}")

    # Connect to PostgreSQL
    print("\nConnecting to PostgreSQL...")
    pg_conn = psycopg2.connect(
        host=PG_CONFIG["host"],
        port=PG_CONFIG["port"],
        dbname=PG_CONFIG["dbname"],
        user=PG_CONFIG["user"],
        password=PG_CONFIG["password"],
        sslmode=PG_CONFIG["sslmode"],
    )

    # Migrate data
    try:
        jobs_inserted = migrate_jobs(sqlite_cur, pg_conn)
        rois_inserted = migrate_rois(sqlite_cur, pg_conn)

        print("\n" + "=" * 60)
        print("Migration Summary:")
        print(f"  Jobs inserted: {jobs_inserted}")
        print(f"  ROIs inserted: {rois_inserted}")
        print("=" * 60)
    except Exception as e:
        print(f"\nMigration failed: {e}")
        pg_conn.rollback()
        raise
    finally:
        sqlite_conn.close()
        pg_conn.close()


if __name__ == "__main__":
    main()