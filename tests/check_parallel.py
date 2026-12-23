from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import sys
import tempfile
from threading import Barrier
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.web import create_app


def main():
    sample = (ROOT / 'data/samples/ОПОП_09.03.01_СИИ_бакалавриат.docx').read_bytes()
    with tempfile.TemporaryDirectory() as folder:
        app = create_app(instance_path=folder, testing=True)
        clients = []
        for i in range(10):
            client = app.test_client()
            data = dict(login=f"parallel{i}", password="test_local_123")
            client.post("/register", data=data)
            assert client.post("/login", data=data).status_code == 302
            clients.append(client)
        clients[0].post("/admin/settings", data=dict(
            method="dictionary", threshold="0.6", hybrid_threshold="0.7",
            w1="0.4", w2="0.6", l1="30", l2="60"))
        ready = Barrier(len(clients), timeout=30)

        def one(client):
            ready.wait()
            start = perf_counter()
            response = client.post("/upload", data={
                "reference_id": "1", "files": (BytesIO(sample), "opop.docx")
            }, content_type="multipart/form-data")
            elapsed = perf_counter() - start
            assert response.status_code == 302
            url = response.headers["Location"]
            result = client.get("/api/analyses/" + url.rstrip("/").split("/")[-1]).get_json()
            assert result["status"] == "done"
            res = result["result"]
            assert res["method"] == "dictionary"
            assert len(res["competencies"]) == 33 and res["conclusion"] == "соответствует"
            assert len(client.get("/api/analyses").get_json()) == 1
            return url, elapsed
        with ThreadPoolExecutor(max_workers=len(clients)) as executor:
            rows = list(executor.map(one, clients))
        assert len({url for url, _ in rows}) == len(clients)
        print(f"Успешно завершено {len(rows)} из {len(clients)} расчётов.")
        seconds = sorted(t for _, t in rows)
        print("Время запроса на загрузку и расчёт, с", ", ".join(f"{t:.2f}" for t in seconds))
        print(f"Максимальное время {seconds[-1]:.2f} с.")


if __name__ == "__main__":
    main()
