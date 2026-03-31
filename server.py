from fastapi import FastAPI, HTTPException, Form, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from threading import Lock, Thread
from collections import OrderedDict
import uvicorn, requests, sys, time, json, os, threading

app = FastAPI()

# --- CONFIGURATION (STRICTLY PRESERVED) ---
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
    <html><head><title>Login | Shop Inventory</title><style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;600;800&display=swap');
        body { margin:0; height:100vh; display:flex; justify-content:center; align-items:center; font-family:'Plus Jakarta Sans', sans-serif;
               background: linear-gradient(rgba(15,23,42,0.85), rgba(15,23,42,0.85)), url('https://images.unsplash.com/photo-1518770660439-4636190af475?w=1920');
               background-size:cover; background-position:center; }
        .card { background:rgba(30,41,59,0.7); padding:50px; border-radius:24px; backdrop-filter:blur(15px); border:1px solid rgba(255,255,255,0.1); text-align:center; width:320px; box-shadow:0 20px 40px rgba(0,0,0,0.4); color:white; }
        input { width:100%; margin:12px 0; padding:14px; border-radius:10px; border:1px solid #334155; background:rgba(15,23,42,0.6); color:white; outline:none; box-sizing: border-box; }
        button { width:100%; padding:14px; background:#38bdf8; border:none; border-radius:10px; font-weight:bold; cursor:pointer; color:#0f172a; font-size:16px; margin-top:10px; }
        button:hover { background: #7dd3fc; }
    </style></head><body><div class="card">
    <h2 style="margin:0 0 10px 0; letter-spacing:-1px;">INVENTORY <span style="color:#38bdf8;">OS</span></h2>
    <p style="color:#94a3b8; font-size:14px; margin-bottom:30px;">Access Secure Distributed Cache</p>
    <form action="/login" method="post"><input name="username" placeholder="Username" required><input name="password" type="password" placeholder="Password" required><button type="submit">AUTHENTICATE</button></form>
    </div></body></html>
    """

@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, user: str = Depends(get_user)):
    query = request.query_params.get("search", "").lower()
    search_result = ""
    if query:
        if query in store:
            item = store[query]
            search_result = f"""
            <div style='background:rgba(16, 185, 129, 0.2); border:1px solid #10b981; padding:15px; border-radius:12px; margin-bottom:25px; backdrop-filter:blur(5px); animation: fadeIn 0.5s;'>
                <span style="color:#10b981;">✔ ITEM LOCATED:</span> <b>{query.upper()}</b> | <span style="color:#38bdf8;">${item['price']}</span> | {item.get('discount',0)}% Off
            </div>"""
        else:
            search_result = f"""
            <div style='background:rgba(239, 68, 68, 0.2); border:1px solid #ef4444; padding:15px; border-radius:12px; margin-bottom:25px; backdrop-filter:blur(5px);'>
                <span style="color:#f87171;">✖ NOT IN STOCK:</span> '{query}' was not found in the current cache.
            </div>"""

    cards_html = ""
    for k, v in reversed(list(store.items())):
        cards_html += f"""
        <div class="product-card">
            <div class="badge">-{v.get('discount',0)}%</div>
            <div style="font-size: 11px; color: #94a3b8; text-transform: uppercase; letter-spacing: 1px;">Asset ID: {abs(hash(k)) % 10000}</div>
            <h3 style="margin: 10px 0; color: #fff; font-size: 19px;">{k.capitalize()}</h3>
            <div style="font-size: 26px; font-weight: 800; color: #38bdf8; margin-bottom: 20px;">${v.get('price', 0)}</div>
            <form action="/web-delete/{k}" method="post">
                <button class="btn-delete">Remove Asset</button>
            </form>
        </div>
        """

    return f"""
    <html><head><title>Shop Inventory | Dashboard</title>
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@300;400;600;800&display=swap');
        body {{ 
            background: linear-gradient(rgba(15, 23, 42, 0.92), rgba(15, 23, 42, 0.92)), 
                        url('https://images.unsplash.com/photo-1441986300917-64674bd600d8?q=80&w=2070&auto=format&fit=crop'); 
            background-size: cover; background-attachment: fixed;
            color: #f1f5f9; font-family: 'Plus Jakarta Sans', sans-serif; margin: 0; padding: 40px; 
        }}
        .header-bar {{ 
            display: flex; justify-content: space-between; align-items: center; 
            background: rgba(30, 41, 59, 0.5); padding: 20px 40px; border-radius: 20px;
            backdrop-filter: blur(10px); border: 1px solid rgba(255,255,255,0.05); margin-bottom: 40px;
        }}
        .main {{ display: flex; gap: 40px; }}
        .sidebar {{ 
            background: rgba(30, 41, 59, 0.7); padding: 30px; border-radius: 24px; 
            width: 320px; border: 1px solid rgba(255,255,255,0.1); height: fit-content;
            backdrop-filter: blur(15px);
        }}
        .inventory-title {{ font-size: 32px; font-weight: 800; margin: 0; letter-spacing:-1.5px; }}
        .inventory-title span {{ color: #38bdf8; }}
        input {{ 
            width: 100%; padding: 12px; margin: 10px 0 20px 0; background: rgba(15, 23, 42, 0.5); 
            border: 1px solid #334155; color: white; border-radius: 12px; font-family: inherit; box-sizing: border-box;
        }}
        .product-card {{ 
            background: rgba(30, 41, 59, 0.6); border-radius: 20px; padding: 25px; 
            width: 210px; border: 1px solid rgba(255,255,255,0.05); transition: 0.3s;
            position: relative; overflow: hidden; backdrop-filter: blur(5px);
        }}
        .product-card:hover {{ transform: translateY(-5px); border-color: #38bdf8; background: rgba(30, 41, 59, 0.8); }}
        .badge {{ 
            position: absolute; top: 15px; right: 15px; background: #0ea5e9; 
            color: white; font-size: 10px; padding: 4px 8px; border-radius: 20px; font-weight: bold;
        }}
        .btn-sync {{ 
            width: 100%; background: #38bdf8; color: #0f172a; padding: 15px; 
            border: none; border-radius: 12px; font-weight: 800; cursor: pointer; transition: 0.2s;
        }}
        .btn-sync:hover {{ background: #7dd3fc; box-shadow: 0 0 20px rgba(56, 189, 248, 0.4); }}
        .btn-delete {{ 
            background: transparent; color: #f87171; border: 1px solid rgba(248, 113, 113, 0.3); 
            padding: 8px; border-radius: 8px; width: 100%; cursor: pointer; transition: 0.2s;
        }}
        .btn-delete:hover {{ background: rgba(248, 113, 113, 0.1); border-color: #f87171; }}
        .status-pill {{ font-size: 12px; background: rgba(16, 185, 129, 0.1); color: #10b981; padding: 5px 12px; border-radius: 50px; border: 1px solid rgba(16, 185, 129, 0.2); }}
        @keyframes fadeIn {{ from {{ opacity: 0; transform: translateY(-10px); }} to {{ opacity: 1; transform: translateY(0); }} }}
    </style>
    </head><body>
        <div class="header-bar">
            <div>
                <h1 class="inventory-title">SHOP <span>INVENTORY</span></h1>
                <div style="display: flex; align-items: center; gap: 10px; margin-top: 5px;">
                    <span class="status-pill">● System Active: Port {CURRENT_PORT}</span>
                    <span style="font-size: 12px; color: #64748b;">LRU Policy: 6 Items Max</span>
                </div>
            </div>
            <div style="display:flex; gap:15px; align-items:center;">
                <form action="/dashboard" method="get" style="display:flex; gap:10px; margin:0;">
                    <input name="search" placeholder="Quick Search..." style="margin:0; width:180px; padding: 10px;">
                    <button type="submit" style="background:#1e293b; color:white; border:1px solid #334155; padding:0 20px; border-radius:10px; cursor:pointer;">Find</button>
                </form>
                <form action="/compact" method="post" style="margin:0;"><button style="background:#10b981; color:white; border:none; padding:12px 20px; border-radius:10px; font-weight:600; cursor:pointer;">Compact Logs</button></form>
                <a href="/logout" style="color:#94a3b8; text-decoration:none; font-size: 14px; margin-left: 10px; border: 1px solid #334155; padding: 10px 15px; border-radius: 10px;">Logout</a>
            </div>
        </div>

        {search_result}

        <div class="main">
            <div class="sidebar">
                <h3 style="margin-top:0; font-weight: 800; letter-spacing: -0.5px;">ITEM MANAGEMENT</h3>
                <p style="color: #94a3b8; font-size: 13px; margin-bottom: 25px;">Update the inventory and sync changes across the network.</p>
                <form action="/web-set" method="post">
                    <label style="font-size: 11px; font-weight: 800; color: #38bdf8; letter-spacing: 1px;">PRODUCT NAME</label><input name="name" placeholder="e.g. Smart Watch" required>
                    <label style="font-size: 11px; font-weight: 800; color: #38bdf8; letter-spacing: 1px;">PRICE ($)</label><input name="price" type="number" placeholder="0.00" required>
                    <label style="font-size: 11px; font-weight: 800; color: #38bdf8; letter-spacing: 1px;">DISCOUNT (%)</label><input name="discount" type="number" value="0">
                    <button type="submit" class="btn-sync">SYNC TO CACHE</button>
                </form>
            </div>
            <div style="flex:1;">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:20px;">
                    <h4 style="margin:0; font-size: 18px; color: #94a3b8;">Active Warehouse Feed</h4>
                    <span style="color: #64748b; font-size: 14px;">Capacity: <b>{len(store)}</b> / 6</span>
                </div>
                <div style="display:flex; flex-wrap:wrap; gap:25px;">{cards_html if cards_html else "<div style='color:#64748b; border: 2px dashed #334155; padding: 60px; border-radius: 24px; width: 100%; text-align: center; background:rgba(30, 41, 59, 0.3);'>No inventory items currently in cache.</div>"}</div>
            </div>
        </div>
    </body></html>
    """

# --- API ENDPOINTS (STRICTLY PRESERVED) ---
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