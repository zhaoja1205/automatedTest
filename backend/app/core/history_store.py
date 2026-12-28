"""
SQLite data access layer for test execution history.

Global (not per-session) history database with WAL mode for
concurrent access.  Stores test runs, per-case results, and
report snapshots.  No ORM, no external dependencies.
"""
import os
import sqlite3
from typing import Any


HISTORY_DB_DEFAULT_PATH = "runtime/history.db"


class HistoryStore:
    """Manages the history SQLite database."""

    def __init__(self, db_path: str = HISTORY_DB_DEFAULT_PATH):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        """Return a new connection with row factory and foreign keys enabled."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        """Create tables and indexes if they don't exist."""
        conn = self._get_conn()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS test_runs (
                    run_id          TEXT PRIMARY KEY,
                    session_id      TEXT NOT NULL,
                    project_id      TEXT DEFAULT '',
                    case_version    TEXT DEFAULT '',
                    status          TEXT NOT NULL DEFAULT 'finished',
                    started_at      TEXT NOT NULL,
                    ended_at        TEXT,
                    duration_seconds REAL DEFAULT 0,
                    excel_filename  TEXT DEFAULT '',
                    excel_path      TEXT DEFAULT '',
                    sheets_used     TEXT DEFAULT '',
                    tester_name     TEXT DEFAULT '',
                    test_version    TEXT DEFAULT '',
                    total_count     INTEGER DEFAULT 0,
                    pass_count      INTEGER DEFAULT 0,
                    fail_count      INTEGER DEFAULT 0,
                    block_count     INTEGER DEFAULT 0,
                    na_count        INTEGER DEFAULT 0,
                    nt_count        INTEGER DEFAULT 0,
                    review_count    INTEGER DEFAULT 0,
                    pass_rate       REAL DEFAULT 0,
                    created_at      TEXT DEFAULT (datetime('now'))
                );
                CREATE INDEX IF NOT EXISTS idx_test_runs_started ON test_runs(started_at DESC);

                CREATE TABLE IF NOT EXISTS test_run_results (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id          TEXT NOT NULL REFERENCES test_runs(run_id) ON DELETE CASCADE,
                    case_id         TEXT NOT NULL,
                    case_key        TEXT DEFAULT '',
                    source_sheet    TEXT DEFAULT '',
                    row_number      INTEGER DEFAULT 0,
                    description     TEXT DEFAULT '',
                    test_steps      TEXT DEFAULT '',
                    expected_result TEXT DEFAULT '',
                    prerequisites   TEXT DEFAULT '',
                    priority        TEXT DEFAULT '',
                    status          TEXT NOT NULL DEFAULT 'NT',
                    actual_result   TEXT DEFAULT '',
                    match_reason    TEXT DEFAULT '',
                    remarks         TEXT DEFAULT '',
                    log_file        TEXT DEFAULT '',
                    duration_seconds REAL DEFAULT 0,
                    tester          TEXT DEFAULT '',
                    test_version    TEXT DEFAULT '',
                    test_date       TEXT DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_run_results_run_id ON test_run_results(run_id);
                CREATE INDEX IF NOT EXISTS idx_run_results_case_id ON test_run_results(case_id);

                CREATE TABLE IF NOT EXISTS test_reports (
                    report_id       TEXT PRIMARY KEY,
                    run_id          TEXT REFERENCES test_runs(run_id) ON DELETE SET NULL,
                    title           TEXT DEFAULT '',
                    report_type     TEXT DEFAULT 'summary',
                    format          TEXT DEFAULT 'html',
                    content         TEXT NOT NULL DEFAULT '',
                    total_count     INTEGER DEFAULT 0,
                    pass_count      INTEGER DEFAULT 0,
                    fail_count      INTEGER DEFAULT 0,
                    pass_rate       REAL DEFAULT 0,
                    tester_name     TEXT DEFAULT '',
                    test_version    TEXT DEFAULT '',
                    created_at      TEXT DEFAULT (datetime('now'))
                );
                CREATE INDEX IF NOT EXISTS idx_reports_run_id ON test_reports(run_id);
                CREATE INDEX IF NOT EXISTS idx_reports_created ON test_reports(created_at DESC);
                """
            )
            # 兼容旧库：新增 remarks 列（保存与下载结果一致的备注内容）
            result_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(test_run_results)")
            }
            if "remarks" not in result_columns:
                conn.execute(
                    "ALTER TABLE test_run_results ADD COLUMN remarks TEXT DEFAULT ''"
                )
            # 兼容旧库：新增 project_id 列（测试记录归属项目外壳）
            run_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(test_runs)")
            }
            if "project_id" not in run_columns:
                conn.execute(
                    "ALTER TABLE test_runs ADD COLUMN project_id TEXT DEFAULT ''"
                )
            # 兼容旧库：新增 case_version 列（本次执行所用用例版本）
            if "case_version" not in run_columns:
                conn.execute(
                    "ALTER TABLE test_runs ADD COLUMN case_version TEXT DEFAULT ''"
                )
            conn.commit()
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Test run CRUD
    # ------------------------------------------------------------------

    def save_run(self, run_data: dict, case_results: list[dict]) -> None:
        """Save a run and its case results in a transaction."""
        with self._get_conn() as conn:
            # Insert run
            run_fields = [
                "run_id", "session_id", "project_id", "case_version", "status",
                "started_at", "ended_at",
                "duration_seconds", "excel_filename", "excel_path", "sheets_used",
                "tester_name", "test_version", "total_count", "pass_count",
                "fail_count", "block_count", "na_count", "nt_count",
                "review_count", "pass_rate",
            ]
            run_placeholders = ",".join([f":{f}" for f in run_fields])
            conn.execute(
                f"INSERT INTO test_runs ({','.join(run_fields)}) "
                f"VALUES ({run_placeholders})",
                {f: run_data.get(f, "") for f in run_fields},
            )

            # Insert results
            if case_results:
                result_fields = [
                    "run_id", "case_id", "case_key", "source_sheet", "row_number",
                    "description", "test_steps", "expected_result", "prerequisites",
                    "priority", "status", "actual_result", "match_reason", "remarks",
                    "log_file", "duration_seconds", "tester", "test_version", "test_date",
                ]
                result_placeholders = ",".join([f":{f}" for f in result_fields])
                conn.executemany(
                    f"INSERT INTO test_run_results ({','.join(result_fields)}) "
                    f"VALUES ({result_placeholders})",
                    [{f: case.get(f, "") for f in result_fields} for case in case_results],
                )

    def list_runs(self, limit: int = 50, offset: int = 0,
                  project_id: str = "", case_version: str = "") -> tuple[list[dict], int]:
        """Return a paginated list of run metadata without case results.

        project_id / case_version 非空时按对应列过滤；为空时不过滤（旧行为）。
        """
        clauses: list[str] = []
        params: list = []
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if case_version:
            clauses.append("case_version = ?")
            params.append(case_version)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._get_conn() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM test_runs {where}", tuple(params)
            ).fetchone()[0]
            rows = conn.execute(
                f"""
                SELECT * FROM test_runs {where}
                ORDER BY started_at DESC
                LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
            runs = [dict(r) for r in rows]
        return runs, total

    def get_run(self, run_id: str) -> dict | None:
        """Return metadata for a single run."""
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM test_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            return dict(row) if row else None

    def get_run_results(self, run_id: str) -> list[dict]:
        """Return all case results for a run."""
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM test_run_results WHERE run_id = ?",
                (run_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_run(self, run_id: str) -> bool:
        """Delete a run and its results (cascading). Return True if found."""
        with self._get_conn() as conn:
            cur = conn.execute(
                "DELETE FROM test_runs WHERE run_id = ?",
                (run_id,),
            )
            return cur.rowcount > 0

    def delete_runs_batch(self, run_ids: list[str]) -> int:
        """批量删除运行记录（级联删除关联结果），返回实际删除数量。"""
        if not run_ids:
            return 0
        with self._get_conn() as conn:
            placeholders = ",".join("?" for _ in run_ids)
            cur = conn.execute(
                f"DELETE FROM test_runs WHERE run_id IN ({placeholders})",
                run_ids,
            )
            return cur.rowcount

    # ------------------------------------------------------------------
    # Compare runs
    # ------------------------------------------------------------------

    def compare_runs(
        self, run_id_1: str, run_id_2: str
    ) -> dict[str, Any]:
        """Compare case results between two runs.

        Returns a dict with:
          - run1 / run2: run metadata
          - diffs: list of per-case comparison records
          - summary: change counts
        """
        run1 = self.get_run(run_id_1)
        run2 = self.get_run(run_id_2)
        results1 = self.get_run_results(run_id_1)
        results2 = self.get_run_results(run_id_2)
        return _build_comparison(run1, run2, results1, results2)

    @staticmethod
    def _is_improved(status_1: str, status_2: str) -> bool:
        """Return True when status changes from a bad state to Pass."""
        return status_2 == "Pass" and status_1 in ("Fail", "BLOCK", "Review")

    @staticmethod
    def _is_regressed(status_1: str, status_2: str) -> bool:
        """Return True when status changes from Pass to a bad state."""
        return status_1 == "Pass" and status_2 in ("Fail", "BLOCK", "Review")

    # ------------------------------------------------------------------
    # Report CRUD
    # ------------------------------------------------------------------

    def save_report(self, report_data: dict) -> None:
        """Save a report snapshot."""
        fields = [
            "report_id", "run_id", "title", "report_type", "format",
            "content", "total_count", "pass_count", "fail_count",
            "pass_rate", "tester_name", "test_version",
        ]
        placeholders = ",".join([f":{f}" for f in fields])
        with self._get_conn() as conn:
            conn.execute(
                f"INSERT INTO test_reports ({','.join(fields)}) "
                f"VALUES ({placeholders})",
                {f: report_data.get(f, "") for f in fields},
            )

    def list_reports(
        self, limit: int = 50, offset: int = 0, project_id: str = ""
    ) -> tuple[list[dict], int]:
        """Return a paginated list of reports without content field.

        project_id 非空时只返回归属于该项目的执行记录生成的报告；为空时不过滤（旧行为）。
        """
        where = ""
        params: list = []
        if project_id:
            where = (
                "WHERE run_id IN (SELECT run_id FROM test_runs WHERE project_id = ?)"
            )
            params.append(project_id)
        with self._get_conn() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM test_reports {where}", tuple(params)
            ).fetchone()[0]
            rows = conn.execute(
                f"""
                SELECT
                    report_id, run_id, title, report_type, format,
                    total_count, pass_count, fail_count, pass_rate,
                    tester_name, test_version, created_at
                FROM test_reports
                {where}
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
            reports = [dict(r) for r in rows]
        return reports, total

    def get_report(self, report_id: str) -> dict | None:
        """Return a full report including content."""
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM test_reports WHERE report_id = ?",
                (report_id,),
            ).fetchone()
            return dict(row) if row else None

    def delete_report(self, report_id: str) -> bool:
        """Delete a report. Return True if it existed."""
        with self._get_conn() as conn:
            cur = conn.execute(
                "DELETE FROM test_reports WHERE report_id = ?",
                (report_id,),
            )
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Maintenance
    # ------------------------------------------------------------------

    def backfill_durations_from_execution_logs(
        self, root_dir: str = "logs/execution"
    ) -> int:
        """用执行日志元数据回填历史记录的 ended_at / status / duration。

        旧版本在任务结束前就保存执行记录，导致 ``ended_at`` 为空、
        ``status`` 停留在 ``running``、``duration_seconds`` 恒为 0。
        执行日志旁的同名 ``.json`` 元数据记录了真实的结束时间与状态，
        可用它修复旧记录。返回修复条数。
        """
        from datetime import datetime

        try:
            from app.core.execution_log import list_execution_logs

            logs = list_execution_logs(limit=100000, root_dir=root_dir)
        except Exception:
            logs = []

        by_run = {
            item.get("run_id"): item
            for item in logs
            if item.get("run_id") and item.get("ended_at")
        }

        repaired = 0
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT run_id, started_at, ended_at, status, duration_seconds "
                "FROM test_runs"
            ).fetchall()
            for row in rows:
                run_id = row["run_id"]
                meta = by_run.get(run_id) or {}
                started_at = row["started_at"]
                ended_at = row["ended_at"] or meta.get("ended_at") or ""
                status = row["status"] or ""
                duration = row["duration_seconds"] or 0.0

                if status not in ("finished", "stopped", "failed"):
                    status = meta.get("status") or "finished"
                    if status not in ("finished", "stopped", "failed"):
                        status = "finished"

                if ended_at:
                    try:
                        t_start = datetime.fromisoformat(
                            str(started_at).replace("Z", "+00:00")
                        )
                        t_end = datetime.fromisoformat(
                            str(ended_at).replace("Z", "+00:00")
                        )
                        if t_end.tzinfo is None and t_start.tzinfo is not None:
                            t_end = t_end.replace(tzinfo=t_start.tzinfo)
                        elif t_end.tzinfo is not None and t_start.tzinfo is None:
                            t_start = t_start.replace(tzinfo=t_end.tzinfo)
                        computed = max((t_end - t_start).total_seconds(), 0.0)
                        if computed > 0:
                            duration = computed
                    except Exception:
                        pass

                if (
                    ended_at == (row["ended_at"] or "")
                    and status == (row["status"] or "")
                    and abs(duration - (row["duration_seconds"] or 0.0)) < 0.01
                ):
                    continue

                conn.execute(
                    "UPDATE test_runs SET ended_at = ?, status = ?, "
                    "duration_seconds = ? WHERE run_id = ?",
                    (ended_at or None, status, duration, run_id),
                )
                repaired += 1
            conn.commit()
        return repaired


def _build_comparison(
    run1: dict | None,
    run2: dict | None,
    results1_list: list[dict],
    results2_list: list[dict],
) -> dict[str, Any]:
    """Build the per-case diff payload for two runs (shared by single/project stores)."""
    results1 = {r["case_id"]: r for r in results1_list}
    results2 = {r["case_id"]: r for r in results2_list}

    all_case_ids = sorted(set(results1.keys()) | set(results2.keys()))

    diffs = []
    changed = 0
    improved = 0
    regressed = 0

    for case_id in all_case_ids:
        r1 = results1.get(case_id, {})
        r2 = results2.get(case_id, {})
        status_1 = r1.get("status", "")
        status_2 = r2.get("status", "")
        description = r1.get("description", "") or r2.get("description", "")

        if status_1 == status_2:
            direction = "unchanged"
        else:
            changed += 1
            if HistoryStore._is_improved(status_1, status_2):
                direction = "improved"
                improved += 1
            elif HistoryStore._is_regressed(status_1, status_2):
                direction = "regressed"
                regressed += 1
            else:
                direction = "different"

        diffs.append(
            {
                "case_id": case_id,
                "description": description,
                "status_1": status_1,
                "status_2": status_2,
                "changed": status_1 != status_2,
                "direction": direction,
            }
        )

    summary = {
        "total": len(all_case_ids),
        "changed": changed,
        "improved": improved,
        "regressed": regressed,
    }

    return {
        "run1": run1,
        "run2": run2,
        "diffs": diffs,
        "summary": summary,
    }


class ProjectHistoryRouter:
    """按项目路由的执行历史 / 报告存储门面（接口与 HistoryStore 保持一致）。

    - 归属项目的执行记录、用例结果与报告写入 ``<项目目录>/test_runs/history.db``；
    - 旧版全局库（默认 ``runtime/history.db``）保留为兼容库：旧记录仍可读，
      无项目归属的新记录 / 报告继续写全局库；
    - 所有读接口同时聚合各项目库与全局库，按时间倒序分页；按 ``run_id`` /
      ``report_id`` 的操作自动定位到记录所在的库。
    """

    def __init__(self, legacy_db_path: str | None = None):
        self.legacy_db_path = legacy_db_path or HISTORY_DB_DEFAULT_PATH
        self._legacy: HistoryStore | None = None
        self._project_stores: dict[str, HistoryStore] = {}

    # ---- 内部：库定位 ----

    @staticmethod
    def _clean_id(value: Any) -> str:
        return str(value or "").strip()

    @staticmethod
    def _creator_store():
        from app.core import creator_store

        return creator_store

    @staticmethod
    def _valid_project_id(project_id: str) -> bool:
        pid = str(project_id or "").strip()
        if not pid or "/" in pid or "\\" in pid or pid in (".", ".."):
            return False
        return not os.path.isabs(pid)

    def _project_exists(self, project_id: str) -> bool:
        if not self._valid_project_id(project_id):
            return False
        try:
            return bool(self._creator_store().project_exists(project_id))
        except Exception:
            return False

    def _legacy_store(self, *, create: bool = False) -> HistoryStore | None:
        if self._legacy is None:
            if not create and not os.path.isfile(self.legacy_db_path):
                return None
            self._legacy = HistoryStore(self.legacy_db_path)
        return self._legacy

    def _project_store(self, project_id: str, *, create: bool = False) -> HistoryStore | None:
        pid = self._clean_id(project_id)
        if not self._project_exists(pid):
            return None
        path = self._creator_store().history_db_path(pid)
        if not create and not os.path.isfile(path):
            return None
        key = os.path.abspath(path)
        store = self._project_stores.get(key)
        if store is None:
            store = HistoryStore(path)
            self._project_stores[key] = store
        return store

    def _project_ids_with_history(self) -> list[str]:
        creator = self._creator_store()
        base = creator.BASE_DIR
        try:
            names = sorted(os.listdir(base))
        except OSError:
            return []
        ids: list[str] = []
        for name in names:
            if not self._valid_project_id(name):
                continue
            try:
                if not os.path.isfile(creator._project_file(name)):
                    continue
                if not os.path.isfile(creator.history_db_path(name)):
                    continue
            except Exception:
                continue
            ids.append(name)
        return ids

    def _all_stores(self) -> list[HistoryStore]:
        """所有已有数据的库，项目库在前（同 ID 去重时项目库优先），全局库在后。"""
        stores: list[HistoryStore] = []
        for pid in self._project_ids_with_history():
            store = self._project_store(pid)
            if store is not None:
                stores.append(store)
        legacy = self._legacy_store()
        if legacy is not None:
            stores.append(legacy)
        return stores

    def _locate_run(self, run_id: str) -> tuple[dict | None, HistoryStore | None]:
        rid = self._clean_id(run_id)
        if not rid:
            return None, None
        for store in self._all_stores():
            run = store.get_run(rid)
            if run is not None:
                return run, store
        return None, None

    def _locate_report(self, report_id: str) -> tuple[dict | None, HistoryStore | None]:
        rid = self._clean_id(report_id)
        if not rid:
            return None, None
        for store in self._all_stores():
            report = store.get_report(rid)
            if report is not None:
                return report, store
        return None, None

    # ---- run CRUD ----

    def save_run(self, run_data: dict, case_results: list[dict]) -> None:
        pid = self._clean_id((run_data or {}).get("project_id"))
        store = self._project_store(pid, create=True) if pid else None
        if store is None:
            store = self._legacy_store(create=True)
        store.save_run(run_data, case_results)

    def list_runs(self, limit: int = 50, offset: int = 0,
                  project_id: str = "", case_version: str = "") -> tuple[list[dict], int]:
        limit = max(int(limit or 0), 0)
        offset = max(int(offset or 0), 0)
        pid = self._clean_id(project_id)
        stores: list[HistoryStore] = []
        if pid:
            project_store = self._project_store(pid)
            if project_store is not None:
                stores.append(project_store)
            legacy = self._legacy_store()
            if legacy is not None:
                stores.append(legacy)
        else:
            stores = self._all_stores()

        by_run_id: dict[str, dict] = {}
        for store in stores:
            rows, _ = store.list_runs(
                limit=1_000_000, offset=0, project_id=pid, case_version=case_version
            )
            for row in rows:
                rid = row.get("run_id")
                if rid not in by_run_id:
                    by_run_id[rid] = row

        merged = list(by_run_id.values())
        merged.sort(
            key=lambda row: (
                str(row.get("started_at") or ""),
                str(row.get("run_id") or ""),
            ),
            reverse=True,
        )
        total = len(merged)
        if limit <= 0:
            return [], total
        return merged[offset:offset + limit], total

    def get_run(self, run_id: str) -> dict | None:
        run, _ = self._locate_run(run_id)
        return run

    def get_run_results(self, run_id: str) -> list[dict]:
        _, store = self._locate_run(run_id)
        if store is None:
            return []
        return store.get_run_results(run_id)

    def delete_run(self, run_id: str) -> bool:
        _, store = self._locate_run(run_id)
        if store is None:
            return False
        return store.delete_run(run_id)

    def delete_runs_batch(self, run_ids: list[str]) -> int:
        ids = [self._clean_id(rid) for rid in (run_ids or []) if self._clean_id(rid)]
        if not ids:
            return 0
        unique_ids = list(dict.fromkeys(ids))
        deleted = 0
        for store in self._all_stores():
            deleted += store.delete_runs_batch(unique_ids)
        return deleted

    def compare_runs(self, run_id_1: str, run_id_2: str) -> dict[str, Any]:
        run1 = self.get_run(run_id_1)
        run2 = self.get_run(run_id_2)
        results1 = self.get_run_results(run_id_1)
        results2 = self.get_run_results(run_id_2)
        return _build_comparison(run1, run2, results1, results2)

    # ---- report CRUD ----

    def save_report(self, report_data: dict) -> None:
        data = dict(report_data or {})
        run_id = self._clean_id(data.get("run_id"))
        if run_id:
            # 报告与执行记录必须落在同一个库（test_reports.run_id 外键）
            _, store = self._locate_run(run_id)
            if store is None:
                pid = self._clean_id(data.get("project_id"))
                store = self._project_store(pid, create=True) if pid else None
                if store is None:
                    store = self._legacy_store(create=True)
        else:
            pid = self._clean_id(data.get("project_id"))
            store = self._project_store(pid, create=True) if pid else None
            if store is None:
                store = self._legacy_store(create=True)
        store.save_report(data)

    def list_reports(self, limit: int = 50, offset: int = 0,
                     project_id: str = "") -> tuple[list[dict], int]:
        limit = max(int(limit or 0), 0)
        offset = max(int(offset or 0), 0)
        pid = self._clean_id(project_id)
        by_report_id: dict[str, dict] = {}
        if pid:
            project_store = self._project_store(pid)
            if project_store is not None:
                # 项目库整库都属于该项目，run_id=NULL 的合并/摘要报告也一并返回
                rows, _ = project_store.list_reports(limit=1_000_000, offset=0, project_id="")
                for row in rows:
                    by_report_id.setdefault(row.get("report_id"), row)
            legacy = self._legacy_store()
            if legacy is not None:
                rows, _ = legacy.list_reports(limit=1_000_000, offset=0, project_id=pid)
                for row in rows:
                    by_report_id.setdefault(row.get("report_id"), row)
        else:
            for store in self._all_stores():
                rows, _ = store.list_reports(limit=1_000_000, offset=0, project_id="")
                for row in rows:
                    by_report_id.setdefault(row.get("report_id"), row)

        merged = list(by_report_id.values())
        merged.sort(
            key=lambda row: (
                str(row.get("created_at") or ""),
                str(row.get("report_id") or ""),
            ),
            reverse=True,
        )
        total = len(merged)
        if limit <= 0:
            return [], total
        return merged[offset:offset + limit], total

    def get_report(self, report_id: str) -> dict | None:
        report, _ = self._locate_report(report_id)
        return report

    def delete_report(self, report_id: str) -> bool:
        _, store = self._locate_report(report_id)
        if store is None:
            return False
        return store.delete_report(report_id)

    # ---- 维护 ----

    def backfill_durations_from_execution_logs(
        self, root_dir: str = "logs/execution"
    ) -> int:
        repaired = 0
        for store in self._all_stores():
            repaired += store.backfill_durations_from_execution_logs(root_dir=root_dir)
        return repaired


# ------------------------------------------------------------------
# Singleton
# ------------------------------------------------------------------
_instance: HistoryStore | ProjectHistoryRouter | None = None


def get_history_store() -> HistoryStore | ProjectHistoryRouter:
    global _instance
    if _instance is None:
        _instance = ProjectHistoryRouter()
    return _instance
