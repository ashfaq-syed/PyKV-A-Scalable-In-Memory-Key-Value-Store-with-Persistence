import requests, time, argparse

class PyKVClient:
    def __init__(self, host="127.0.0.1", port=8000):
        self.base_url = f"http://{host}:{port}"

    def set_item(self, key, price, discount=0):
        payload = {"name": key.lower(), "price": price, "discount": discount}
        return requests.post(f"{self.base_url}/set", json=payload).json()

    def get_item(self, key):
        res = requests.get(f"{self.base_url}/get/{key.lower()}")
        return res.json() if res.status_code == 200 else "Not Found"

    def run_benchmark(self, ops=20):
        print(f"--- Benchmark ({ops} Ops) ---")
        t0 = time.time()
        for i in range(ops): self.set_item(f"test_{i}", 100+i, 5)
        total = time.time() - t0
        print(f"Total: {total:.4f} | Speed: {total/ops:.6f} s/op")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["set", "get", "bench"])
    parser.add_argument("--key"); parser.add_argument("--val", type=int); parser.add_argument("--disc", type=int, default=0)
    args = parser.parse_args(); client = PyKVClient()

    if args.action == "set": print(client.set_item(args.key, args.val, args.disc))
    elif args.action == "get": print(client.get_item(args.key))
    elif args.action == "bench": client.run_benchmark()