from fastapi import FastAPI, HTTPException, Form, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from threading import Lock, Thread
from collections import OrderedDict
import uvicorn, requests, sys, time, json, os, threading

app = FastAPI()

# --- CONFIGURATION ---
PRIMARY_PORT, SECONDARY_PORT = 8000, 8001
USER_DB = {"admin": "password123"}
active_sessions, store, lock = set(), OrderedDict(), Lock()
CURRENT_PORT = int(sys.argv[1]) if len(sys.argv) > 1 else PRIMARY_PORT
LOG_FILE = f"db_{CURRENT_PORT}.log"
COMPACTION_INTERVAL = 300  # 5 Minutes

# --- PERSISTENCE & STRICT LRU LOGIC ---
def log_operation(cmd, key, val=None):
    entry = {"cmd": cmd, "key": key, "val": val}
    with open(LOG_FILE, "a") as f:
        f.write(json.dumps(entry) + "\n")

def enforce_lru():
    """Strictly maintains 6 items limit"""
    while len(store) > 6:
        store.popitem(last=False)

def recover_data():
    """Restores data with LRU enforcement"""
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE, "r") as f:
            for line in f:
                try:
                    data = json.loads(line)
                    if data['cmd'] == "SET":
                        store[data['key']] = data['val']
                        store.move_to_end(data['key'])
                        enforce_lru()
                    elif data['cmd'] == "DEL":
                        store.pop(data['key'], None)
                except: continue
        print(f"--- Recovery System: {len(store)} items restored ---")

def compact_log():
    """Deletes duplicates from log file"""
    with lock:
        with open(LOG_FILE, "w") as f:
            for k, v in store.items():
                f.write(json.dumps({"cmd": "SET", "key": k, "val": v}) + "\n")
        print(f"--- Log Compaction Success at {time.strftime('%H:%M:%S')} ---")

def auto_compact_worker():
    while True:
        time.sleep(COMPACTION_INTERVAL)
        compact_log()

# Startup Actions
recover_data()
threading.Thread(target=auto_compact_worker, daemon=True).start()

# --- REPLICATION WITH LRU ---
def replicate(cmd, key, val=None):
    target = SECONDARY_PORT if CURRENT_PORT == PRIMARY_PORT else PRIMARY_PORT
    try: requests.post(f"http://127.0.0.1:{target}/sync", json={"cmd": cmd, "key": key, "val": val}, timeout=0.5)
    except: pass

@app.post("/sync")
async def sync_data(data: dict):
    with lock:
        if data['cmd'] == "SET":
            store[data['key']] = data['val']
            store.move_to_end(data['key'])
            enforce_lru()
        elif data['cmd'] == "DEL":
            store.pop(data['key'], None)
        log_operation(data['cmd'], data['key'], data.get('val'))
    return {"status": "synced"}

# --- AUTH & UI ---
def get_user(request: Request):
    user = request.cookies.get("session")
    if user not in active_sessions: raise HTTPException(status_code=401)
    return user

@app.get("/", response_class=HTMLResponse)
async def login_ui():
    return """
    <html><head><title>Login</title><style>
        body { margin:0; height:100vh; display:flex; justify-content:center; align-items:center; font-family:'Segoe UI';
               background: linear-gradient(rgba(15,23,42,0.85), rgba(15,23,42,0.85)), url('https://images.unsplash.com/photo-1518770660439-4636190af475?w=1920');
               background-size:cover; background-position:center; }
        .card { background:rgba(30,41,59,0.7); padding:50px; border-radius:24px; backdrop-filter:blur(15px); border:1px solid rgba(255,255,255,0.1); text-align:center; width:320px; box-shadow:0 20px 40px rgba(0,0,0,0.4); color:white; }
        input { width:100%; margin:12px 0; padding:14px; border-radius:10px; border:none; background:rgba(15,23,42,0.6); color:white; outline:none; }
        button { width:100%; padding:14px; background:#38bdf8; border:none; border-radius:10px; font-weight:bold; cursor:pointer; }
    </style></head><body><div class="card"><h2>PYKV LOGIN</h2><form action="/login" method="post"><input name="username" placeholder="Username" required><input name="password" type="password" placeholder="Password" required><button type="submit">AUTHENTICATE</button></form></div></body></html>
    """

@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, user: str = Depends(get_user)):
    query = request.query_params.get("search", "").lower()
    search_result = ""
    if query:
        if query in store:
            item = store[query]
            search_result = f"<div style='background:#0369a1; padding:15px; border-radius:10px; margin-bottom:20px;'>🔍 Found: <b>{query}</b> | ${item['price']} | {item.get('discount',0)}% Off</div>"
        else:
            search_result = f"<div style='background:#991b1b; padding:15px; border-radius:10px; margin-bottom:20px;'>'{query}' not found.</div>"

    cards_html = ""
    for k, v in reversed(list(store.items())):
        cards_html += f"""
        <div style="background:#1e293b; border-radius:15px; padding:20px; width:210px; border:1px solid #334155;">
            <div style="display:flex; justify-content:space-between; align-items:center;">
                <span style="color:#38bdf8; font-weight:bold;">{k}</span>
                <span style="background:rgba(239,68,68,0.2); color:#f87171; font-size:11px; padding:3px 6px; border-radius:5px;">-{v.get('discount',0)}%</span>
            </div>
            <h1 style="margin:15px 0; color:white;">${v.get('price', 0)}</h1>
            <form action="/web-delete/{k}" method="post"><button style="background:rgba(239, 68, 68, 0.1); color:#f87171; border:1px solid #ef4444; padding:8px; border-radius:6px; width:100%; cursor:pointer;">Remove</button></form>
        </div>
        """
    return f"""
    <html><head><title>Dashboard</title><style>
        body {{ background:#0f172a; color:white; font-family:sans-serif; padding:40px; }}
        .main {{ display:flex; gap:40px; }}
        .sidebar {{ background:#1e293b; padding:30px; border-radius:20px; width:340px; border:1px solid #334155; height:fit-content; }}
        input {{ width:100%; padding:12px; margin:8px 0; background:#0f172a; border:1px solid #334155; color:white; border-radius:8px; }}
    </style></head><body>
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:30px;">
            <h1>PYKV <span style="color:#38bdf8;">DASHBOARD</span></h1>
            <div style="display:flex; gap:10px;">
                <form action="/dashboard" method="get" style="display:flex; gap:5px; margin:0;">
                    <input name="search" placeholder="Find item..." style="margin:0; width:150px;">
                    <button type="submit" style="background:#0369a1; color:white; border:none; padding:10px; border-radius:8px; cursor:pointer;">Find</button>
                </form>
                <form action="/compact" method="post" style="margin:0;"><button style="background:#10b981; color:white; border:none; padding:10px; border-radius:8px; cursor:pointer;">Compact Now</button></form>
                <a href="/logout" style="color:#f87171; border:1px solid #f87171; padding:10px 15px; border-radius:8px; text-decoration:none;">Logout</a>
            </div>
        </div>
        {search_result}
        <div class="main">
            <div class="sidebar">
                <h3>Manage Item</h3>
                <form action="/web-set" method="post">
                    <label>Name</label><input name="name" required>
                    <label>Price</label><input name="price" type="number" required>
                    <label>Discount %</label><input name="discount" type="number" value="0">
                    <button type="submit" style="width:100%; background:#38bdf8; color:#0f172a; padding:15px; border:none; border-radius:10px; font-weight:bold; cursor:pointer; margin-top:10px;">SYNC TO CACHE</button>
                </form>
            </div>
            <div style="flex:1;">
                <h4>Inventory (Port: {CURRENT_PORT}) &bull; {len(store)}/6 Capacity</h4>
                <div style="display:flex; flex-wrap:wrap; gap:20px;">{cards_html if cards_html else "Cache is empty."}</div>
            </div>
        </div>
    </body></html>
    """

# --- API ENDPOINTS ---
@app.post("/set")
async def set_item(data: dict):
    with lock:
        store[data['name']] = data
        store.move_to_end(data['name'])
        enforce_lru()
        log_operation("SET", data['name'], data)
    Thread(target=replicate, args=("SET", data['name'], data)).start()
    return {"status": "success"}

@app.get("/get/{name}")
async def get_item(name: str):
    if name in store: return store[name]
    raise HTTPException(status_code=404)

@app.delete("/delete/{name}")
async def delete_item(name: str):
    with lock:
        if name in store:
            store.pop(name); log_operation("DEL", name)
            Thread(target=replicate, args=("DEL", name)).start()
            return {"status": "deleted"}
    raise HTTPException(status_code=404)

@app.post("/web-set")
async def web_set(name: str = Form(...), price: int = Form(...), discount: int = Form(0)):
    await set_item({"name": name.lower(), "price": price, "discount": discount})
    return RedirectResponse(url="/dashboard", status_code=303)

@app.post("/web-delete/{name}")
async def web_delete(name: str):
    await delete_item(name)
    return RedirectResponse(url="/dashboard", status_code=303)

@app.post("/compact")
async def manual_compact():
    compact_log(); return RedirectResponse(url="/dashboard", status_code=303)

@app.post("/login")
async def login(username: str = Form(...), password: str = Form(...)):
    if USER_DB.get(username) == password:
        active_sessions.add(username)
        res = RedirectResponse(url="/dashboard", status_code=303); res.set_cookie("session", username); return res
    return HTMLResponse("Login Failed")

@app.get("/logout")
async def logout():
    res = RedirectResponse(url="/", status_code=303); res.delete_cookie("session"); return res

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=CURRENT_PORT)