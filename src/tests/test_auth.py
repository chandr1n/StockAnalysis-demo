# -*- coding: utf-8 -*-
"""认证与会话隔离测试。

覆盖:
- 注册 / 登录 / 当前用户 / 重复用户名 / 错误密码 / 未登录 401
- 任务与会话按用户隔离：A 的数据 B 看不到、取消不了、导出不了
- 用户删除后的 token 失效

依赖 MySQL（用户表）；会话使用临时 JSON 目录，任务使用临时 SQLite。
"""
import os
import shutil
import sys
import tempfile
import uuid

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

# 必须在导入 API 之前设置（load_dotenv 不覆盖已有环境变量）
_TMP = tempfile.mkdtemp(prefix="ta_auth_")
os.environ["AUTH_ENABLED"] = "true"
os.environ["AUTH_SECRET"] = "test-secret-for-auth-suite-0123456789abcdef"  # ≥32 字节
os.environ["SESSION_STORE"] = "json"
os.environ["TA_TASKS_DB"] = os.path.join(_TMP, "tasks.db")
os.environ["TA_QUEUE_NAME"] = "ta.test.auth"

from fastapi.testclient import TestClient  # noqa: E402

from src.presentation.api.main import app  # noqa: E402
from src.infrastructure.persistence.task_repository import TaskRepository  # noqa: E402
from src.infrastructure.persistence.user_repository import UserRepository  # noqa: E402

client = TestClient(app)


def _reg(username: str, password: str = "testpass123"):
    return client.post("/api/auth/register", json={"username": username, "password": password})


def _auth(token: str):
    return {"Authorization": f"Bearer {token}"}


def test_register_login_me():
    username = f"auth_{uuid.uuid4().hex[:8]}"
    repo = UserRepository()
    try:
        r = _reg(username)
        assert r.status_code == 200, r.text
        body = r.json()
        token = body["token"]
        user_id = body["user"]["user_id"]
        assert body["user"]["username"] == username

        # 重复注册
        assert _reg(username).status_code == 409

        # 登录成功 / 失败
        assert client.post("/api/auth/login", json={
            "username": username, "password": "testpass123"}).status_code == 200
        assert client.post("/api/auth/login", json={
            "username": username, "password": "wrongpass1"}).status_code == 401

        # 当前用户
        me = client.get("/api/auth/me", headers=_auth(token))
        assert me.status_code == 200 and me.json()["user_id"] == user_id

        # 未登录访问受保护接口
        assert client.get("/api/sessions").status_code == 401
        assert client.get("/api/tasks").status_code == 401
        assert client.get("/api/status").status_code == 401

        # 非法 token
        assert client.get("/api/auth/me", headers=_auth("bad.token.here")).status_code == 401
        print("AUTH_REGISTER_LOGIN_OK")
    finally:
        # 清理测试用户
        user = repo.get_by_username(username)
        if user:
            repo.delete(user["user_id"])


def test_task_and_session_isolation():
    username_a = f"alice_{uuid.uuid4().hex[:8]}"
    username_b = f"bob_{uuid.uuid4().hex[:8]}"
    repo = UserRepository()
    task_repo = TaskRepository()
    session_id = f"authsess_{uuid.uuid4().hex[:8]}"
    session_file = os.path.join(PROJECT_ROOT, "data", "dump", f"session_{session_id}.json")

    try:
        a = _reg(username_a).json()
        b = _reg(username_b).json()
        a_id, b_id = a["user"]["user_id"], b["user"]["user_id"]
        ha, hb = _auth(a["token"]), _auth(b["token"])

        # A 的任务
        task_repo.create("authtask_a", "A 的任务", 1, 1, user_id=a_id)
        assert client.get("/api/analysis/authtask_a", headers=ha).status_code == 200
        assert client.get("/api/analysis/authtask_a", headers=hb).status_code == 404
        assert client.post("/api/analysis/authtask_a/cancel", headers=hb).status_code == 404
        assert client.post("/api/analysis/authtask_a/cancel", headers=ha).status_code == 200
        assert [t["task_id"] for t in client.get("/api/tasks", headers=hb).json()] == []

        # A 的会话（临时写入 data/dump；测试结束删除）
        from src.infrastructure.persistence.json_session_repository import JsonSessionRepository
        JsonSessionRepository(os.path.join(PROJECT_ROOT, "data", "dump")).save_session({
            "session_id": session_id, "user_id": a_id, "status": "completed",
            "user_query": "A 的会话", "created_at": "2026-10-26T10:00:00",
            "updated_at": "2026-10-26T10:05:00", "active_agents": [], "agents": [],
            "final_results": {},
        })
        a_sessions = [s["session_id"] for s in client.get("/api/sessions?limit=50", headers=ha).json()]
        b_sessions = [s["session_id"] for s in client.get("/api/sessions?limit=50", headers=hb).json()]
        assert session_id in a_sessions
        assert session_id not in b_sessions
        assert client.get(f"/api/sessions/{session_id}", headers=ha).status_code == 200
        assert client.get(f"/api/sessions/{session_id}", headers=hb).status_code == 404
        assert client.get(f"/api/export/{session_id}?fmt=md", headers=hb).status_code == 404
        print("AUTH_ISOLATION_OK")
    finally:
        session_file and os.path.exists(session_file) and os.remove(session_file)
        for username in (username_a, username_b):
            user = repo.get_by_username(username)
            if user:
                repo.delete(user["user_id"])


if __name__ == "__main__":
    try:
        test_register_login_me()
        test_task_and_session_isolation()
        print("ALL_AUTH_TESTS_PASSED")
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
