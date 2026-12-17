import os
import sys
import json
import asyncio
import re
import unicodedata

if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
import subprocess
import threading
import queue
import zipfile
import hashlib
import shutil
from telethon import TelegramClient

from contextlib import asynccontextmanager

app = FastAPI(title="BD Telegram Web UI")

# Dossier du projet (racine)
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(PROJECT_DIR)
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

# Variables globales
current_process = None
telegram_client = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global telegram_client
    config_path = os.path.join(PROJECT_DIR, "config.json")
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)
            
        api_id = config.get("api_id")
        api_hash = config.get("api_hash")
        session_name = config.get("session_name", "telegram_bd_session")
        session_path = os.path.join(PROJECT_DIR, session_name)
        
        if api_id and api_hash:
            # Gestion du lock SQLite : on réessaie plusieurs fois si la session est brièvement verrouillée au redémarrage
            for attempt in range(5):
                try:
                    telegram_client = TelegramClient(session_path, api_id, api_hash)
                    await telegram_client.connect()
                    print("TelegramClient connecté dans l'interface Web !")
                    break
                except Exception as e:
                    print(f"Erreur de connexion Telegram (tentative {attempt + 1}/5) : {e}")
                    telegram_client = None
                    await asyncio.sleep(1)

    initial_mtime = os.path.getmtime(__file__)
    async def _watch_self_reload():
        while True:
            await asyncio.sleep(2)
            try:
                if os.path.getmtime(__file__) != initial_mtime:
                    active_running = [t for t in active_download_tasks.values() if not t.done()]
                    if not active_running:
                        if telegram_client:
                            try:
                                await telegram_client.disconnect()
                            except Exception:
                                pass
                        os._exit(0)
            except Exception:
                pass
    reload_watcher_task = asyncio.create_task(_watch_self_reload())
    
    yield
    
    reload_watcher_task.cancel()
    
    for t in list(active_download_tasks.values()):
        try:
            t.cancel()
        except Exception:
            pass
    if telegram_client:
        await telegram_client.disconnect()
        print("TelegramClient déconnecté.")

app = FastAPI(title="BD Telegram Web UI", lifespan=lifespan)

# Template de la page d'accueil avec un terminal virtuel
INDEX_HTML = r"""
<!DOCTYPE html>
<html lang="fr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>BD Telegram Tracker</title>
    <link rel="icon" href="data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 100 100%22><text y=%22.9em%22 font-size=%2290%22>📚</text></svg>">
    <style>
* {box-sizing:border-box;margin:0;padding:0}
:root {--card-w:180px}
body {font-family:'Segoe UI',system-ui,-apple-system,sans-serif;background:#0f172a;color:#e2e8f0;min-height:100vh;padding-bottom:24px}
header {position:sticky;top:0;z-index:50;background:#0f172af5;
  border-bottom:1px solid #1e293b;padding:8px 16px;display:flex;flex-direction:column;gap:8px}
h1 {font-size:1.1rem;color:#60a5fa;flex:0 0 auto;white-space:nowrap;font-weight:700;letter-spacing:-0.2px}

/* Top Bar & Sub Bar */
.topbar {display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;width:100%}
.brand-scan-bar {display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.channel-pill {display:flex;align-items:center;gap:6px;background:#1e293b;padding:4px 8px;border-radius:8px;border:1px solid #334155;flex-wrap:wrap}
#header-channel-select {background:#0f172a;color:#38bdf8;font-weight:700;border:1px solid #38bdf840;border-radius:6px;padding:4px 8px;font-size:0.8rem;cursor:pointer;outline:none;max-width:210px;text-overflow:ellipsis}
.date-pill {display:flex;align-items:center;gap:4px;background:#0f172a;padding:4px 8px;border-radius:6px;border:1px solid #334155;cursor:pointer;font-size:0.78rem;white-space:nowrap}
.date-pill:hover {border-color:#38bdf8}
.scan-actions-inline {display:flex;align-items:center;gap:5px}

/* Unified Search Box */
.unified-search {flex:1;min-width:240px;max-width:480px;display:flex;align-items:center;background:#1e293b;border:1px solid #334155;border-radius:9px;padding:3px;gap:4px}
.search-tabs {display:flex;background:#0f172a;border-radius:6px;padding:2px;gap:2px;flex-shrink:0}
.search-tab {background:transparent;border:none;color:#94a3b8;padding:4px 8px;border-radius:5px;font-size:0.72rem;font-weight:600;cursor:pointer;white-space:nowrap;transition:all .15s}
.search-tab.active {background:#3b82f6;color:#fff}
.search-pane {display:none;flex:1;align-items:center;gap:4px;min-width:0}
.search-pane.active {display:flex}
.search-pane input[type="text"] {flex:1;width:0 !important;min-width:60px;background:transparent !important;border:none !important;color:#f1f5f9;padding:4px 6px;font-size:0.8rem;outline:none}

/* Right Quick Utilities */
.utility-bar {display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.dl-trigger-btn {display:flex;align-items:center;gap:6px;background:#1e293b;border:1px solid #334155;border-radius:8px;padding:5px 10px;cursor:pointer;font-size:0.78rem;color:#e2e8f0;transition:all .2s}
.dl-trigger-btn:hover {border-color:#38bdf8;background:#243247}

/* Subbar: Filters + Status + Selection */
.subbar {display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding-top:4px;border-top:1px solid #1e293b80}
.filters-status-wrap {display:flex;align-items:center;gap:8px;min-width:0;flex:1}
.filters {display:flex;gap:5px;overflow-x:auto;scrollbar-width:none;-ms-overflow-style:none;padding-bottom:1px}
.filters::-webkit-scrollbar {display:none}
.fb {background:#1e293b;border:1px solid #334155;color:#94a3b8;padding:4px 10px;
  border-radius:20px;cursor:pointer;font-size:0.74rem;transition:all .2s;white-space:nowrap;flex-shrink:0}
.fb.active {background:#3b82f6;border-color:#3b82f6;color:#fff;font-weight:600}
#scan-status {font-size:0.76rem;color:#38bdf8;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:260px}

.selection-toolbar {display:flex;align-items:center;gap:7px;flex-wrap:wrap}
.zoom-wrap {display:flex;align-items:center;gap:5px;font-size:0.72rem;color:#64748b;white-space:nowrap}
#zoom {width:70px;accent-color:#3b82f6}
.actions {display:flex;gap:6px;align-items:center;flex-wrap:wrap}
#counter {font-size:0.75rem;color:#94a3b8;white-space:nowrap}
.btn {background:#1e293b;border:1px solid #334155;color:#cbd5e1;padding:5px 10px;
  border-radius:7px;cursor:pointer;font-size:0.75rem;transition:all .2s;white-space:nowrap;display:inline-flex;align-items:center;gap:4px}
.btn:hover:not(:disabled) {border-color:#3b82f6;color:#60a5fa}
.btn:disabled {opacity:0.5;cursor:not-allowed}
.btn-primary {background:#3b82f6;color:white;border-color:#2563eb;font-weight:600}
.btn-primary:hover:not(:disabled) {background:#2563eb;color:white}
.btn-download {background:#8b5cf6;border:none;color:#fff;padding:5px 12px;
  border-radius:8px;cursor:pointer;font-weight:700;font-size:0.78rem;transition:background .2s;white-space:nowrap}
.btn-download:hover:not(:disabled) {background:#7c3aed}
.btn-download:disabled {opacity:0.45;cursor:not-allowed}

/* Grid & Cards */
.grid {display:grid;grid-template-columns:repeat(auto-fill,minmax(var(--card-w),1fr));gap:12px;padding:14px 16px}
.card {position:relative;border-radius:10px;overflow:hidden;background:#1e293b;
  cursor:pointer;transition:transform .2s,box-shadow .2s,border-color .2s;border:2px solid transparent;display:flex;flex-direction:column}
.card:hover {transform:translateY(-2px);box-shadow:0 8px 24px #00000070;z-index:2}
.card.selected {border-color:#22c55e;box-shadow:0 0 0 3px #22c55e30}
.cover {width:100%;aspect-ratio:3/4;object-fit:cover;object-position:left center;display:block;background:#0f172a;cursor:zoom-in}
.cover.lazy-cover {opacity:0.15;transition:opacity .25s ease}
.cover.lazy-cover.loaded {opacity:1}
.card-info {padding:7px 9px 9px;display:flex;flex-direction:column;gap:4px;flex:1}
.card-title {font-size:0.75rem;font-weight:600;line-height:1.3;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-bottom:1px}
.card-meta {font-size:0.65rem;color:#64748b;line-height:1.3}
.badge {display:inline-block;padding:2px 7px;border-radius:10px;font-size:0.65rem;font-weight:700;align-self:flex-start;cursor:pointer;transition:filter 0.2s}
.badge:hover {filter:brightness(1.3)}
.badge.NOUVEAU {background:#052e16;color:#22c55e;border:1px solid #22c55e40}
.badge.INCERTAIN {background:#1c1407;color:#f59e0b;border:1px solid #f59e0b40}
.badge.DOUBLON {background:#2e0505;color:#ef4444;border:1px solid #ef444440}
.checkmark {position:absolute;top:7px;right:7px;width:28px;height:28px;border-radius:50%;
  background:#0f172add;border:2px solid #94a3b8;color:#94a3b8;display:flex;align-items:center;justify-content:center;
  font-size:13px;font-weight:700;cursor:pointer;transition:all .2s;z-index:10;box-shadow:0 2px 6px #00000080}
.checkmark:hover {border-color:#22c55e;color:#22c55e;background:#0f172a;transform:scale(1.1)}
.card.selected .checkmark {background:#22c55e;border-color:#22c55e;color:#fff;box-shadow:0 0 8px #22c55e80;transform:scale(1.05)}
.bdt-link {position:absolute;top:7px;left:7px;width:26px;height:26px;border-radius:50%;
  background:#1e293bdd;color:#60a5fa;display:flex;align-items:center;justify-content:center;
  font-size:12px;text-decoration:none;opacity:0;transition:opacity .2s;border:1px solid #3b82f660;z-index:10}
.card:hover .bdt-link {opacity:1}

.pin-link {position:absolute;top:7px;right:40px;width:28px;height:28px;border-radius:50%;
  background:#0f172add;color:#94a3b8;display:flex;align-items:center;justify-content:center;
  font-size:13px;cursor:pointer;opacity:0;transition:all .2s;border:1px solid #94a3b860;z-index:10;box-shadow:0 2px 6px #00000080}
.card:hover .pin-link {opacity:1}
.pin-link:hover {transform:scale(1.1);border-color:#f59e0b;color:#f59e0b;background:#0f172a}
.pin-link.pinned {opacity:1 !important;background:#f59e0b !important;color:#ffffff !important;border:2px solid #fbbf24 !important;box-shadow:0 0 10px rgba(245,158,11,0.8);transform:scale(1.05)}

.exclude-link {position:absolute;top:7px;right:73px;width:28px;height:28px;border-radius:50%;
  background:#0f172add;color:#f87171;display:flex;align-items:center;justify-content:center;
  font-size:12px;cursor:pointer;opacity:0;transition:all .2s;border:1px solid #ef444460;z-index:10;box-shadow:0 2px 6px #00000080}
.card:hover .exclude-link {opacity:1}
.exclude-link:hover {transform:scale(1.1);border-color:#ef4444;color:#ef4444;background:#0f172a;box-shadow:0 0 10px rgba(239,68,68,0.5)}

/* Carte Suivante moderne */
.card-next-page {
  display: flex !important;
  flex-direction: column !important;
  align-items: center !important;
  justify-content: center !important;
  background: linear-gradient(145deg, #1e293b, #0f172a) !important;
  border: 1px solid rgba(99, 102, 241, 0.45) !important;
  border-radius: 8px !important;
  cursor: pointer !important;
  min-height: 250px !important;
  padding: 20px !important;
  transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1) !important;
  position: relative;
  overflow: hidden;
  box-shadow: 0 4px 15px rgba(0, 0, 0, 0.25) !important;
}
.card-next-page::before {
  content: '';
  position: absolute;
  top: 0; left: 0; right: 0; height: 3px;
  background: linear-gradient(90deg, #38bdf8, #818cf8, #c084fc);
}
.card-next-page:hover {
  transform: translateY(-4px) !important;
  border-color: #818cf8 !important;
  box-shadow: 0 12px 28px -5px rgba(99, 102, 241, 0.4) !important;
  background: linear-gradient(145deg, #24344d, #131d31) !important;
}
.card-next-icon {
  width: 56px;
  height: 56px;
  border-radius: 50%;
  background: linear-gradient(135deg, #4f46e5, #06b6d4);
  display: flex;
  align-items: center;
  justify-content: center;
  color: white;
  font-size: 24px;
  box-shadow: 0 4px 14px rgba(79, 70, 229, 0.45);
  margin-bottom: 14px;
  transition: transform 0.25s ease, box-shadow 0.25s ease;
}
.card-next-page:hover .card-next-icon {
  transform: scale(1.12);
  box-shadow: 0 6px 20px rgba(79, 70, 229, 0.6);
}
.card-next-title {
  font-size: 15px;
  font-weight: 700;
  color: #f8fafc;
  text-align: center;
  letter-spacing: 0.3px;
  transition: color 0.2s ease;
}
.card-next-page:hover .card-next-title {
  color: #38bdf8;
}

/* Switch toggle */
#toggle-filter-slider:before {
  position: absolute;
  content: "";
  height: 18px;
  width: 18px;
  left: 3px;
  bottom: 3px;
  background-color: white;
  transition: .3s;
  border-radius: 50%;
}
input:checked + #toggle-filter-slider {
  background-color: #22c55e !important;
}
input:checked + #toggle-filter-slider:before {
  transform: translateX(20px);
}


/* Progress bar inside card */
.progress-container { width:100%; background-color:#0f172a; border-radius:4px; overflow:hidden; height:6px; display:none; margin-top:4px;}
.progress-bar { width:0%; height:100%; background-color:#38bdf8; transition:width 0.2s; }
.dl-status { font-size:10px; color:#cbd5e1; text-align:right; display:none; margin-top:2px;}

/* Tooltip */
#tooltip {position:fixed;background:#1e293b;color:#e2e8f0;padding:7px 12px;border-radius:7px;
  font-size:0.78rem;pointer-events:none;display:none;z-index:200;max-width:440px;
  word-break:break-all;border:1px solid #334155;box-shadow:0 4px 16px #00000060;line-height:1.5}

/* Modals */
.modal-overlay {position:fixed;inset:0;background:#000000b0;z-index:100;
  display:none;align-items:center;justify-content:center;padding:16px}
.modal-content {background:#1e293b;border-radius:12px;width:100%;max-width:700px;
  max-height:85vh;display:flex;flex-direction:column;border:1px solid #334155; padding:20px;}
.modal-hdr {display:flex;align-items:center;justify-content:space-between;
  margin-bottom:15px; border-bottom:1px solid #334155; padding-bottom:10px;}
.modal-hdr h2 {font-size:1.1rem; color:#38bdf8;}
.modal-close {background:none;border:none;color:#94a3b8;font-size:1.5rem;cursor:pointer}
.modal-close:hover {color:white;}
.settings-grid {display:grid; grid-template-columns:auto 1fr auto 1fr; gap:15px; align-items:center;}
input[type="date"], input[type="text"], input[type="number"] {padding:6px 10px;border-radius:4px;border:1px solid #475569;background:#0f172a;color:white;width:100%;}
.form-label {font-size:0.85rem;font-weight:600;color:#cbd5e1;text-align:right;}
.help-text {font-size:0.65rem;color:#64748b;margin-top:2px;}

#modal-results { margin-top: 15px; max-height: 300px; overflow-y: auto; display: flex; flex-direction: column; gap: 8px; }
.modal-result-item { background: #0f172a; padding: 10px; border-radius: 4px; cursor: pointer; border: 1px solid #334155; font-size: 13px; }
.modal-result-item:hover { background: #334155; border-color: #38bdf8; }

#no-results {display:none;text-align:center;padding:60px 20px;color:#64748b;font-size:0.95rem}

/* Downloads Modal Columns */
.dl-modal-columns {display:flex;gap:18px;height:470px;min-height:0}
.dl-col {flex:1;display:flex;flex-direction:column;min-width:0;min-height:0}
.dl-col-left {border-right:1px solid #334155;padding-right:15px}
.dl-mobile-tabs {display:none;gap:6px;margin-bottom:10px;background:#0f172a;padding:4px;border-radius:8px}
.dl-mobile-tab {flex:1;background:transparent;border:none;color:#94a3b8;padding:7px;border-radius:6px;font-size:0.8rem;font-weight:600;cursor:pointer}
.dl-mobile-tab.active {background:#3b82f6;color:#fff}

/* Mobile & Touch Responsive */
@media (hover: none), (max-width: 768px) {
  .bdt-link, .pin-link, .exclude-link {opacity:0.92}
}

@media (max-width: 768px) {
  :root {--card-w:145px}
  body {padding-bottom:64px}
  header {padding:6px 8px;gap:5px}
  h1 {font-size:0.95rem}
  .topbar {gap:5px}
  .brand-scan-bar {width:100%;gap:5px}
  .channel-pill {width:100%;justify-content:space-between;flex-wrap:nowrap;padding:3px 6px;gap:4px}
  #header-channel-select {max-width:none;flex:1;min-width:0;font-size:0.75rem;padding:3px 6px}
  .date-pill {padding:3px 6px;font-size:0.72rem}
  .scan-actions-inline .btn {padding:3px 8px !important;font-size:0.73rem}
  .utility-bar {width:100%;justify-content:space-between;order:2;gap:4px}
  .utility-bar .btn, .dl-trigger-btn {flex:1;justify-content:center;padding:5px 4px;font-size:0.72rem}
  .unified-search {max-width:100%;width:100%;min-width:0;order:3;padding:2px}
  .search-tab {padding:3px 6px;font-size:0.68rem}
  .search-pane input[type="text"] {font-size:0.76rem;padding:3px 5px}
  .hide-mobile {display:none !important}
  .subbar {gap:4px;padding-top:3px}
  .filters-status-wrap {width:100%;justify-content:space-between}
  .fb {padding:3px 8px;font-size:0.7rem}
  .zoom-wrap {display:none !important}
  #scan-status {max-width:110px;font-size:0.68rem}
  /* Floating bottom selection bar on mobile (positioned relative to viewport) */
  .selection-toolbar {
    position:fixed;bottom:0;left:0;right:0;z-index:80;
    background:#0f172af8;
    border-top:1px solid #334155;padding:7px 10px calc(7px + env(safe-area-inset-bottom));
    justify-content:space-between;box-shadow:0 -4px 20px rgba(0,0,0,0.6)
  }
  .grid {gap:10px;padding:10px}
  .modal-overlay {padding:8px}
  .modal-content {padding:14px;max-height:92vh}
  .settings-grid {grid-template-columns:1fr;gap:8px}
  .form-label {text-align:left;margin-top:4px}
  .dl-mobile-tabs {display:flex}
  .dl-modal-columns {flex-direction:column;height:68vh}
  .dl-col-left {border-right:none;padding-right:0}
  .dl-col.mobile-hidden {display:none !important}
}
</style>
</head>
<body>

<header>
  <!-- Barre principale : Marque + Canal/Scan + Recherche unifiée + Outils -->
  <div class="topbar" id="header-4-zones">
      <div class="brand-scan-bar">
          <h1>📚 BD Telegram</h1>
          <div class="channel-pill">
              <select id="header-channel-select" onchange="changeActiveChannel(parseInt(this.value))" title="Canal Telegram actif"></select>
              <div class="date-pill" onclick="openHeaderDatePicker()" title="Changer la date de départ du scan chronologique">
                  <span>📅</span>
                  <span id="header-channel-date-display" style="color:#60a5fa;font-weight:700;">--/--/----</span>
                  <span id="title-scan-date" style="display:none;"></span>
                  <input type="date" id="header-channel-date" onchange="onHeaderDateChange(this.value); updateDateDisplay(this.value);" style="position:absolute;opacity:0;width:1px;height:1px;pointer-events:none;">
              </div>
              <div class="scan-actions-inline">
                  <button class="btn" id="btn-scan-prev" style="display:none;background:#8b5cf6;color:white;border:none;padding:5px 8px;vertical-align:middle;" onclick="goPreviousPage()" title="Page précédente"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" style="display:block;"><polyline points="15 18 9 12 15 6"></polyline></svg></button>
                  <button class="btn btn-primary" id="btn-scan" onclick="startDynamicScan()" style="padding:4px 10px;">🚀 Scanner</button>
                  <button class="btn" id="btn-scan-next" style="display:none;background:#8b5cf6;color:white;border:none;padding:5px 8px;vertical-align:middle;" onclick="startDynamicScan(true, null)" title="Page suivante"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" style="display:block;"><polyline points="9 18 15 12 9 6"></polyline></svg></button>
                  <button class="btn" id="btn-scan-stop" style="display:none;background:#ef4444;color:white;border:none;padding:4px 8px;" onclick="stopScan()" title="Arrêter le scan">🛑</button>
              </div>
          </div>
      </div>

      <!-- Barre de recherche 3-en-1 (Filtrer grille / Telegram / Disque Everything) -->
      <div class="unified-search">
          <div class="search-tabs">
              <button type="button" class="search-tab active" id="tab-search-grid" onclick="switchSearchMode('grid')" title="Filtrer les BD affichées à l'écran">Grille</button>
              <button type="button" class="search-tab" id="tab-search-tg" onclick="switchSearchMode('tg')" title="Chercher une BD dans l'historique du canal Telegram">Telegram</button>
              <button type="button" class="search-tab" id="tab-search-local" onclick="switchSearchMode('local')" title="Chercher sur vos disques locaux via Everything">Disque</button>
          </div>
          <!-- Mode 1 : Filtrer la grille -->
          <div class="search-pane active" id="pane-search-grid">
              <input id="search" type="text" placeholder="🔍 Filtrer les BD affichées..." oninput="applyFilters()">
          </div>
          <!-- Mode 2 : Recherche Telegram -->
          <div class="search-pane" id="pane-search-tg">
              <input type="text" id="tg-search" placeholder="Chercher un titre sur Telegram..." onkeydown="if(event.key==='Enter') startTgSearch()">
              <button class="btn" id="btn-search-prev" style="display:none;background:#8b5cf6;color:white;border:none;padding:4px 7px;vertical-align:middle;" onclick="goPreviousPage()" title="Résultats précédents"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" style="display:block;"><polyline points="15 18 9 12 15 6"></polyline></svg></button>
              <button class="btn btn-primary" id="btn-search-main" onclick="startTgSearch()" style="padding:3px 8px;">🔍</button>
              <button class="btn" id="btn-search-next" style="display:none;background:#8b5cf6;color:white;border:none;padding:4px 7px;vertical-align:middle;" onclick="startDynamicScan(true, currentSearchQuery)" title="Résultats suivants"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" style="display:block;"><polyline points="9 18 15 12 9 6"></polyline></svg></button>
              <button class="btn" id="btn-search-stop" style="display:none;background:#ef4444;color:white;border:none;padding:3px 7px;" onclick="stopScan()" title="Arrêter">🛑</button>
          </div>
          <!-- Mode 3 : Recherche locale Everything -->
          <div class="search-pane" id="pane-search-local">
              <input type="text" id="local-search" placeholder="Chercher sur mes disques (Everything)..." onkeydown="if(event.key==='Enter') executeLocalSearch()">
              <button class="btn btn-primary" id="btn-everything" onclick="executeLocalSearch()" style="padding:3px 8px;">🔍</button>
              <button class="btn" id="btn-everything-back" onclick="goBack()" style="display:none;background:#64748b;color:white;border:none;padding:3px 8px;">🔙</button>
          </div>
      </div>

      <!-- Boutons rapides : Téléchargements, Pile à lire, Exclusions, Config -->
      <div class="utility-bar">
          <div class="dl-trigger-btn" onclick="document.getElementById('downloads-modal').style.display='flex'; renderDownloadsModal();" title="Ouvrir le gestionnaire de téléchargements">
              <div id="queue-indicator"><span style="color:#94a3b8;">🛒 0</span></div>
              <div id="global-dl-indicator" style="display:none;color:#38bdf8;"></div>
          </div>
          <button class="btn" id="btn-pile" style="background:#f59e0b;color:white;border:none;font-weight:600;" onclick="togglePileALire()" title="Voir ma pile à lire">📚 <span class="hide-mobile">Pile à lire</span></button>
          <button class="btn" id="btn-local-dups" style="background:#1e293b;color:#38bdf8;border:1px solid #38bdf850;" onclick="toggleDuplicatesView()" title="Analyser et comparer les doublons sur tous vos dossiers BD + Komga">⚖️ <span class="hide-mobile">Doublons</span></button>
          <button class="btn" id="btn-scrap-queue" style="background:#1e293b;color:#a78bfa;border:1px solid #8b5cf650;" onclick="toggleScrapView()" title="Voir la liste d'attente des BD non scrappées / non classées">🏷️ <span class="hide-mobile">À scrapper</span></button>
          <button class="btn" id="header-btn-exclusions" style="background:#1e293b;color:#f87171;border:1px solid #ef444450;" onclick="openExclusionsModal()" title="Gérer la liste des séries exclues">
              🚫 <span id="header-exclusions-count">0</span>
              <span id="header-exclusions-status-pill" class="hide-mobile" style="font-size:10px;padding:1px 5px;border-radius:10px;background:#22c55e20;color:#4ade80;border:1px solid #22c55e40;">Actif</span>
          </button>
          <span id="header-scan-excluded-badge" style="display:none;background:#7f1d1d;color:#fca5a5;border:1px solid #ef444460;padding:4px 7px;border-radius:6px;font-size:11px;font-weight:600;cursor:pointer;" onclick="openExclusionsModal()" title="Exclusions détectées lors de ce scan">0</span>
          <button class="btn" onclick="document.getElementById('settings-modal').style.display='flex'; renderSettingsChannelsList();" title="Paramètres & Canaux">⚙️ <span class="hide-mobile">Config</span></button>
      </div>
  </div>

  <!-- Sous-barre : Filtres de statut + État du scan + Sélection / Panier -->
  <div class="subbar" id="scan-controls">
      <div class="filters-status-wrap" id="filter-container">
          <div class="filters">
              <button class="fb" data-f="ALL" onclick="toggleFilter('ALL')">Tous <span id="cnt-ALL"></span></button>
              <button class="fb active" data-f="NOUVEAU" onclick="toggleFilter('NOUVEAU')">Nouveaux <span id="cnt-NOUVEAU"></span></button>
              <button class="fb active" data-f="INCERTAIN" onclick="toggleFilter('INCERTAIN')">Incertains <span id="cnt-INCERTAIN"></span></button>
              <button class="fb" data-f="DOUBLON" onclick="toggleFilter('DOUBLON')">Doublons <span id="cnt-DOUBLON"></span></button>
          </div>
          <span id="scan-status">Prêt.</span>
      </div>

      <div class="selection-toolbar">
          <div class="zoom-wrap" title="Taille des pochettes">🔍 <input type="range" id="zoom" min="130" max="320" value="180" oninput="setZoom(this.value)"></div>
          <span id="counter">0 visible / 0 sélec.</span>
          <div class="actions">
              <button class="btn" onclick="selectAllVisible()">Tout cocher</button>
              <button class="btn" onclick="deselectAll()">Décocher</button>
              <button id="export-btn" class="btn-download" disabled onclick="addToQueueFromSelection()">📥 Panier (0)</button>
          </div>
      </div>
  </div>
</header>


<div id="grid" class="grid"></div>
<div id="pile-grid" class="grid" style="display:none;"></div>
<div id="everything-grid" style="display:none; flex-direction:column; gap:5px; margin: 20px;"></div>
<div id="duplicates-view" style="display:none; flex-direction:column; gap:12px; margin: 16px 20px;"></div>
<div id="scrap-view" style="display:none; flex-direction:column; gap:12px; margin: 16px 20px;"></div>
<div id="no-results">Aucun album pour ce filtre ou la galerie est vide.</div>

<!-- Modal Config -->
<div class="modal-overlay" id="settings-modal" onclick="closeModal('settings-modal')">
  <div class="modal-content" onclick="event.stopPropagation()" style="max-width: 720px; width: 95%;">
    <div class="modal-hdr">
      <h2>⚙️ Paramètres & Gestion des Canaux</h2>
      <button class="modal-close" onclick="closeModal('settings-modal')">&times;</button>
    </div>
    
    <div style="overflow-y: auto; max-height: 72vh; padding-right: 5px; display: flex; flex-direction: column; gap: 16px;">
        <!-- Section Canaux Telegram & Dates -->
        <div style="background: #0f172a; padding: 14px; border-radius: 8px; border: 1px solid #334155;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom: 10px;">
                <h3 style="font-size: 13px; color: #38bdf8; margin:0; text-transform:uppercase; font-weight: bold;">📡 Canaux Telegram & Dates de Départ</h3>
                <span style="font-size: 11px; color: #94a3b8;">Progression individuelle par canal</span>
            </div>
            
            <div id="settings-channels-list" style="display:flex; flex-direction:column; gap:8px;">
                <!-- Rendu dynamique des canaux -->
            </div>

            <!-- Formulaire d'ajout de canal -->
            <div style="display:flex; gap:8px; align-items:center; margin-top: 12px; background: #1e293b; padding: 10px; border-radius: 6px; border: 1px dashed #475569; flex-wrap:wrap;">
                <input type="text" id="new-channel-id" placeholder="ID du canal (ex: -1001774120183)" style="flex:1; min-width:180px; padding:6px 10px; border-radius:4px; border:1px solid #475569; background:#0f172a; color:white; font-size:12px;">
                <div style="display:flex; align-items:center; gap:6px;">
                    <label for="new-channel-date" style="font-size:11px; color:#94a3b8;">Départ :</label>
                    <input type="date" id="new-channel-date" style="padding:5px 8px; border-radius:4px; border:1px solid #475569; background:#0f172a; color:white; font-size:12px;" title="Date de départ (optionnelle)">
                </div>
                <button class="btn btn-primary" onclick="addNewChannel()" style="padding:6px 12px; font-size:12px; white-space:nowrap;">➕ Ajouter</button>
            </div>
        </div>

        <!-- Section Paramètres Généraux -->
        <div class="settings-grid" style="gap: 12px;">
            <div class="form-label">Dossiers BD Locaux :</div>
            <div>
                <input type="text" id="bd_search_paths" onchange="updateConfig()" placeholder="ex: F:\BD, F:\Téléchargements">
                <div class="help-text">Dossiers pour Everything séparés par des virgules.</div>
            </div>
            <div class="form-label">Mots-clés (Filtre) :</div>
            <div>
                <input type="text" id="filename_filter" onchange="updateConfig()" placeholder="ex: 2025, 2026, Casterman">
                <div class="help-text">Séparés par des virgules.</div>
            </div>
            <div class="form-label">Téléchargements // :</div>
            <div>
                <input type="number" id="download_concurrency" onchange="updateConfig()" min="1" max="20">
                <div class="help-text">Fichiers téléchargés en simultané.</div>
            </div>
            <div class="form-label">Limite d'affichage (Max) :</div>
            <div>
                <input type="number" id="max_gallery_size" onchange="updateConfig()">
                <div class="help-text">Nombre max de BD affichées.</div>
            </div>
            <div class="form-label">Seuil Doublon :</div>
            <div>
                <input type="number" id="fuzzy_threshold_duplicate" onchange="updateConfig()" min="0" max="100">
                <div class="help-text">Score (0-100) pour ROUGE.</div>
            </div>
            <div class="form-label">Seuil Incertain :</div>
            <div>
                <input type="number" id="fuzzy_threshold_review" onchange="updateConfig()" min="0" max="100">
                <div class="help-text">Score (0-100) pour ORANGE.</div>
            </div>
        </div>

        <!-- Section Komga & Bibliothèque F:\BD -->
        <div style="background: #0f172a; padding: 14px; border-radius: 8px; border: 1px solid #334155;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom: 10px; flex-wrap:wrap; gap:8px;">
                <h3 style="font-size: 13px; color: #38bdf8; margin:0; text-transform:uppercase; font-weight: bold;">🔌 Komga (Métadonnées) & Classement</h3>
                <button class="btn btn-primary" onclick="testKomgaConnection()" style="padding:4px 10px; font-size:11px;">🔌 Tester Komga</button>
            </div>
            <div class="settings-grid" style="gap: 10px;">
                <div class="form-label">Activer Komga :</div>
                <div style="display:flex; align-items:center; gap:8px;">
                    <input type="checkbox" id="komga_enabled" onchange="updateConfig()" style="width:16px; height:16px; accent-color:#38bdf8; cursor:pointer;">
                    <span class="help-text" style="margin:0;">Utiliser l'API Komga pour la détection de doublons</span>
                </div>
                <div class="form-label">URL Komga :</div>
                <div>
                    <input type="text" id="komga_url" onchange="updateConfig()" placeholder="http://127.0.0.1:25600">
                </div>
                <div class="form-label">Clé API Komga :</div>
                <div>
                    <input type="text" id="komga_api_key" onchange="updateConfig()" placeholder="X-API-Key (recommandé)">
                </div>
                <div class="form-label">Login Komga :</div>
                <div>
                    <input type="text" id="komga_username" onchange="updateConfig()" placeholder="Optionnel si Clé API">
                </div>
                <div class="form-label">Mot de passe :</div>
                <div>
                    <input type="password" id="komga_password" onchange="updateConfig()" placeholder="Optionnel si Clé API" style="padding:6px 10px;border-radius:4px;border:1px solid #475569;background:#0f172a;color:white;width:100%;">
                </div>
                <div class="form-label">Dossier Bibliothèque :</div>
                <div>
                    <input type="text" id="library_root" onchange="updateConfig()" placeholder="F:\BD">
                </div>
                <div class="form-label">Clé API Groq :</div>
                <div>
                    <input type="password" id="groq_api_key" onchange="updateConfig()" placeholder="gsk_... (optionnel, détecté aussi via .env)" style="padding:6px 10px;border-radius:4px;border:1px solid #475569;background:#0f172a;color:white;width:100%;">
                </div>
            </div>
        </div>
    </div>
  </div>
</div>

<!-- Modal Recherche -->
<div class="modal-overlay" id="search-modal" onclick="closeModal('search-modal')">
    <div class="modal-content" onclick="event.stopPropagation()">
        <div class="modal-hdr">
            <h2>🔍 Recherche sur le disque</h2>
            <button class="modal-close" onclick="closeModal('search-modal')">&times;</button>
        </div>
        <div style="display:flex; gap:10px;">
            <input type="text" id="modal-query" style="flex-grow:1; font-size:14px;" placeholder="Titre de la BD..." onkeydown="if(event.key==='Enter') executeModalSearch()">
            <button class="btn btn-primary" id="modal-search-btn" onclick="executeModalSearch()">Chercher</button>
            <button class="btn" style="background:#ef4444; color:white; border:none;" onclick="resetManualResult()">Annuler</button>
        </div>
        <div id="modal-results">
            <div class="help-text">Entrez un titre pour chercher.</div>
        </div>
    </div>
</div>



<!-- Modal Séries Exclues (Liste Noire) -->
<div class="modal-overlay" id="exclusions-modal" onclick="closeModal('exclusions-modal')">
    <div class="modal-content" onclick="event.stopPropagation()" style="max-width:760px; width:95%;">
        <div class="modal-hdr">
            <h2 style="color:#ef4444; margin:0; display:flex; align-items:center; gap:8px;">🚫 Séries et BD exclues des scans</h2>
            <button class="modal-close" onclick="closeModal('exclusions-modal')">&times;</button>
        </div>
        
        <!-- Barre d'état du filtrage et bascule globale -->
        <div style="background:#0f172a; padding:12px 16px; border-radius:8px; border:1px solid #334155; margin:12px 0; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
            <div style="display:flex; align-items:center; gap:12px;">
                <label style="position:relative; display:inline-block; width:44px; height:24px; margin:0; cursor:pointer;">
                    <input type="checkbox" id="toggle-filter-exclusions" onchange="toggleExclusionFiltering(this.checked)" style="opacity:0; width:0; height:0;">
                    <span id="toggle-filter-slider" style="position:absolute; cursor:pointer; top:0; left:0; right:0; bottom:0; background-color:#ef4444; transition:.3s; border-radius:24px;"></span>
                </label>
                <div>
                    <div id="filter-status-title" style="font-weight:700; font-size:13px; color:#f8fafc;">Filtrage des exclusions actif</div>
                    <div id="filter-status-subtitle" style="font-size:11px; color:#94a3b8;">Les BD de ces séries sont ignorées lors des scans Telegram</div>
                </div>
            </div>
            <div id="scan-exclusions-pill" style="display:none; background:#7f1d1d40; border:1px solid #ef444480; padding:4px 12px; border-radius:20px; font-size:12px; color:#fca5a5; font-weight:600;">
                Dernier scan : <span id="scan-exclusions-pill-count">0</span> BD masquées
            </div>
        </div>

        <!-- Section des exclusions déclenchées au dernier scan -->
        <div id="scan-triggered-container" style="display:none; background:#18181b; border:1px solid #3f3f46; border-radius:8px; padding:10px 14px; margin-bottom:12px;">
            <div style="font-size:12px; font-weight:700; color:#f87171; text-transform:uppercase; margin-bottom:6px; display:flex; justify-content:space-between;">
                <span>🎯 Exclusions actives lors du scan en cours / récent :</span>
                <span id="scan-triggered-total" style="color:#fca5a5;"></span>
            </div>
            <div id="scan-triggered-list" style="display:flex; flex-wrap:wrap; gap:6px;"></div>
        </div>

        <!-- Champ d'ajout -->
        <div style="display:flex; gap:8px; margin-bottom:12px;">
            <input type="text" id="new-exclusion-input" placeholder="Ajouter une série à exclure (ex: Mister No, Bleck, Akim)..." style="flex:1; padding:8px 12px; border-radius:6px; border:1px solid #475569; background:#0f172a; color:white; font-size:13px;" onkeydown="if(event.key==='Enter') addExclusionKeyword()">
            <button class="btn" onclick="addExclusionKeyword()" style="background:#ef4444; color:white; border:none; padding:8px 16px; font-weight:600; cursor:pointer;">➕ Ajouter</button>
        </div>

        <!-- Outils de navigation et recherche dans les exclusions -->
        <div style="display:flex; gap:10px; align-items:center; margin-bottom:8px; justify-content:space-between; flex-wrap:wrap;">
            <div style="position:relative; flex:1; min-width:200px;">
                <input type="text" id="search-exclusions-input" placeholder="🔍 Filtrer les exclusions ci-dessous..." oninput="onSearchExclusionsInput(this.value)" style="width:100%; padding:6px 10px 6px 12px; border-radius:6px; border:1px solid #334155; background:#0f172a; color:#f1f5f9; font-size:12px;">
            </div>
            <div style="display:flex; gap:6px; align-items:center;">
                <button class="btn" id="btn-sort-exclusions-az" onclick="toggleExclusionsSort('AZ')" style="background:#1e293b; color:#cbd5e1; border:1px solid #475569; padding:4px 8px; font-size:11px; cursor:pointer;" title="Trier par ordre alphabétique">🔤 A-Z</button>
                <button class="btn" id="btn-sort-exclusions-raw" onclick="toggleExclusionsSort('RAW')" style="background:#1e293b; color:#cbd5e1; border:1px solid #475569; padding:4px 8px; font-size:11px; cursor:pointer;" title="Ordre de la configuration">🕒 Ordre</button>
                <button class="btn" onclick="cleanExclusionDuplicates()" style="background:#1e293b; color:#f59e0b; border:1px solid #f59e0b50; padding:4px 8px; font-size:11px; cursor:pointer;" title="Supprimer les variantes redondantes (ex: Fluide_Glacial si Fluide Glacial existe)">🧹 Nettoyer variantes</button>
            </div>
        </div>

        <div style="display:flex; justify-content:space-between; align-items:center; font-size:11px; color:#64748b; margin-bottom:6px; font-weight:600; text-transform:uppercase;">
            <span id="exclusions-list-header">Liste des exclusions (<span id="exclusions-shown-count">0</span>) :</span>
            <span id="exclusions-total-badge" style="color:#94a3b8;"></span>
        </div>

        <div id="exclusions-list" style="display:flex; flex-wrap:wrap; gap:6px; max-height:280px; overflow-y:auto; padding:12px; background:#0f172a; border-radius:6px; border:1px solid #334155; min-height:100px; align-content:flex-start;">
            <!-- Badges dynamiques des mots-clés -->
        </div>
    </div>
</div>

<!-- Modal Confirmer Exclusion -->
<div class="modal-overlay" id="exclude-confirm-modal" onclick="closeModal('exclude-confirm-modal')">
    <div class="modal-content" onclick="event.stopPropagation()" style="max-width:480px; width:92%;">
        <div class="modal-hdr">
            <h2 style="color:#ef4444; margin:0; display:flex; align-items:center; gap:8px;">🚫 Exclure une série</h2>
            <button class="modal-close" onclick="closeModal('exclude-confirm-modal')">&times;</button>
        </div>
        <div style="margin: 14px 0 10px 0; font-size:13px; color:#cbd5e1; line-height:1.5;">
            Série ou mot-clé à exclure définitivement des scans :<br>
            <span style="font-size:11px; color:#94a3b8;">(Exclut automatiquement avec ou sans tirets/underscores)</span>
        </div>
        <div style="display:flex; flex-direction:column; gap:12px;">
            <input type="text" id="exclude-modal-input" style="width:100%; font-size:14px; padding:10px 12px; border-radius:6px; border:1px solid #475569; background:#0f172a; color:white;" onkeydown="if(event.key==='Enter') confirmExcludeFromModal()">
            <div style="display:flex; justify-content:flex-end; gap:10px; margin-top:6px;">
                <button class="btn" style="background:#334155; color:#cbd5e1; border:none; padding:8px 16px;" onclick="closeModal('exclude-confirm-modal')">Annuler</button>
                <button class="btn btn-primary" style="background:#ef4444; border-color:#dc2626; padding:8px 16px; font-weight:600;" onclick="confirmExcludeFromModal()">🚫 Exclure</button>
            </div>
        </div>
    </div>
</div>

<!-- Modal Downloads -->
<div class="modal-overlay" id="downloads-modal" onclick="closeModal('downloads-modal')">
    <div class="modal-content" onclick="event.stopPropagation()" style="max-width:960px;">
        <div class="modal-hdr">
            <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
                <h2 style="margin:0;">📥 Téléchargements</h2>
                <button class="btn" style="background:#2563eb; color:white; border:none; padding:4px 9px; font-size:11px;" onclick="savePersistentQueue(false)" title="Sauvegarder la file et les téléchargements en cours sur le disque">💾 Sauvegarder</button>
                <button class="btn" style="background:#475569; color:white; border:none; padding:4px 9px; font-size:11px;" onclick="loadPersistentQueue(true)" title="Restaurer la liste sauvegardée depuis le disque">📂 Restaurer</button>
            </div>
            <button class="modal-close" onclick="closeModal('downloads-modal')">&times;</button>
        </div>
        <!-- Onglets Mobile pour basculer entre Panier et En cours -->
        <div class="dl-mobile-tabs">
            <button type="button" class="dl-mobile-tab active" id="tab-dl-cart" onclick="switchDownloadsTab('cart')">🛒 À télécharger (<span id="modal-queue-count-mob">0</span>)</button>
            <button type="button" class="dl-mobile-tab" id="tab-dl-active" onclick="switchDownloadsTab('active')">⏳ En cours / Terminés</button>
        </div>
        <div class="dl-modal-columns">
            <!-- Colonne Panier -->
            <div class="dl-col dl-col-left" id="dl-col-cart">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; gap:6px; flex-wrap:wrap;">
                    <h3 style="font-size:14px; color:#38bdf8; margin:0;">🛒 À télécharger (<span id="modal-queue-count">0</span>)</h3>
                    <div style="display:flex; gap:4px; align-items:center; flex-wrap:wrap;">
                        <button id="btn-select-all-queue" class="btn" style="background:#334155; color:#e2e8f0; border:none; padding:4px 7px; font-size:11px; display:none;" onclick="toggleSelectAllQueue()" title="Tout cocher / décocher dans le panier">☑️ R.A.Z / Tout</button>
                        <button id="btn-start-selected-queue" class="btn" style="background:#0284c7; color:white; border:none; padding:4px 8px; font-size:11px; display:none;" onclick="startSelectedQueuedDownloads()">▶️ Lancer sélection (0)</button>
                        <button id="btn-start-queue" class="btn" style="background:#22c55e; color:white; border:none; padding:4px 8px; font-size:11px; display:none;" onclick="startQueuedDownloads()">🚀 Lancer Tout</button>
                        <button id="btn-clear-queue" class="btn" style="background:#ef4444; color:white; border:none; padding:4px 8px; font-size:11px; display:none;" onclick="clearQueue()">🗑️ Vider</button>
                    </div>
                </div>
                <div id="queue-list" style="flex:1; overflow-y:auto; display:flex; flex-direction:column; gap:8px;">
                    <div class="help-text">Le panier est vide.</div>
                </div>
            </div>
            <!-- Colonne En Cours -->
            <div class="dl-col mobile-hidden" id="dl-col-active">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; gap:6px; flex-wrap:wrap;">
                    <h3 style="font-size:14px; color:#38bdf8; margin:0;">⏳ En cours / Terminés <span id="dl-speed" style="font-size:0.8rem; color:#94a3b8; font-weight:normal;"></span></h3>
                    <div style="display:flex; gap:6px; flex-wrap:wrap;">
                        <button class="btn" style="background:#3b82f6; color:white; border:none; padding:4px 8px; font-size:11px;" onclick="returnWaitingDownloadsToQueue()" title="Annuler les téléchargements en attente et les remettre dans la colonne 'À télécharger' pour choisir lesquels lancer">⬅️ Remettre attentes au panier</button>
                        <button id="btn-pause-all-dl" class="btn" style="background:#f59e0b; color:white; border:none; padding:4px 8px; font-size:11px;" onclick="toggleAllDownloadsPause()">⏸️ Tout suspendre</button>
                        <button class="btn" style="background:#ef4444; color:white; border:none; padding:4px 8px; font-size:11px;" onclick="cancelAllDownloads()">Annuler actifs</button>
                    </div>
                </div>
                <div id="dl-global-eta-banner" style="display:none; background:#0f172a; padding:6px 10px; border-radius:5px; border:1px solid #334155; font-size:12px; color:#38bdf8; margin-bottom:8px;">
                    ⏱️ <span id="dl-global-eta-text">Calcul du temps restant...</span>
                </div>
                <div id="downloads-list" style="flex:1; overflow-y:auto; display:flex; flex-direction:column; gap:8px;">
                    <div class="help-text">Aucun téléchargement en cours.</div>
                </div>
            </div>
        </div>
    </div>
</div>

<!-- Modal Zoom Pochette (Lightbox) -->
<div class="modal-overlay" id="image-modal" onclick="closeModal('image-modal')" style="background: rgba(0, 0, 0, 0.88); backdrop-filter: blur(6px); z-index: 2000; cursor: zoom-out;">
    <div style="position: relative; max-width: 95vw; max-height: 95vh; display: flex; flex-direction: column; align-items: center; justify-content: center;" onclick="event.stopPropagation()">
        <button class="modal-close" onclick="closeModal('image-modal')" style="position: absolute; top: -14px; right: -14px; background: #1e293b; color: white; border: 2px solid #475569; border-radius: 50%; width: 34px; height: 34px; font-size: 20px; line-height: 1; display: flex; align-items: center; justify-content: center; z-index: 2001; cursor: pointer; box-shadow: 0 4px 12px rgba(0,0,0,0.6);" title="Fermer (Échap)">&times;</button>
        <div style="position: relative; display: flex; align-items: center; justify-content: center;">
            <button type="button" id="image-modal-prev" onclick="event.stopPropagation(); setPreviewArchivePage((window._previewArchive?.page || 0) - 1)" style="display:none; position:absolute; left:8px; z-index:2001; background:rgba(15,23,42,0.78); color:white; border:1px solid #475569; border-radius:50%; width:40px; height:40px; font-size:18px; cursor:pointer; align-items:center; justify-content:center;" title="Page précédente (←)">◀</button>
            <img id="image-modal-img" src="" alt="Pochette BD" onclick="if(window._previewJustSwiped){window._previewJustSwiped=false;return;} toggleImageModalFullscreen()" title="Cliquer sur l'image pour passer en plein écran (cliquer dehors pour fermer)" style="max-width: 90vw; max-height: 76vh; object-fit: contain; border-radius: 8px; box-shadow: 0 12px 40px rgba(0,0,0,0.9); border: 1px solid #334155; display: block; cursor: zoom-in; touch-action: pan-y;">
            <button type="button" id="image-modal-next" onclick="event.stopPropagation(); setPreviewArchivePage((window._previewArchive?.page || 0) + 1)" style="display:none; position:absolute; right:8px; z-index:2001; background:rgba(15,23,42,0.78); color:white; border:1px solid #475569; border-radius:50%; width:40px; height:40px; font-size:18px; cursor:pointer; align-items:center; justify-content:center;" title="Page suivante (→)">▶</button>
        </div>
        <div id="image-modal-pager" style="display:none; margin-top:6px; color:#38bdf8; font-size:12px; font-weight:600;"></div>
        <div id="image-modal-title" style="margin-top: 6px; color: #f1f5f9; font-size: 1rem; font-weight: 600; text-align: center; max-width: 85vw; text-shadow: 0 2px 6px rgba(0,0,0,0.9); word-break: break-word;"></div>
        <div id="image-modal-actions" style="display: none; gap: 8px; flex-wrap: wrap; justify-content: center; margin-top: 10px;"></div>
    </div>
</div>

<!-- Modal Liste des Doublons Locaux -->
<div class="modal-overlay" id="duplicates-modal" onclick="closeModal('duplicates-modal')">
    <div class="modal-content" onclick="event.stopPropagation()" style="max-width:860px; width:96%;">
        <div class="modal-hdr">
            <h2>⚖️ Doublons Locaux Détectés</h2>
            <button class="modal-close" onclick="closeModal('duplicates-modal')">&times;</button>
        </div>
        <div style="display:flex; gap:8px; margin-bottom:10px; flex-wrap:wrap;">
            <input type="text" id="dups-search-input" placeholder="Filtrer par série (ex: Astérix, Blacksad)..." style="flex:1; min-width:180px;" onkeydown="if(event.key==='Enter') loadLocalDuplicates()">
            <button class="btn btn-primary" onclick="loadLocalDuplicates()">🔍 Analyser</button>
        </div>
        <div id="dups-groups-list" style="overflow-y:auto; max-height:65vh; display:flex; flex-direction:column; gap:10px;">
            <div class="help-text">Cliquez sur "Analyser" pour rechercher les doublons dans vos dossiers BD.</div>
        </div>
    </div>
</div>

<!-- Modal Comparateur & Feuilleteur côte à côte -->
<div class="modal-overlay" id="compare-modal" onclick="closeModal('compare-modal')" style="z-index: 1100;">
    <div id="compare-modal-content" class="modal-content" onclick="event.stopPropagation()" style="max-width:1100px; width:98%; max-height:94vh;">
        <div class="modal-hdr">
            <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap;">
                <h2 id="compare-modal-title" style="margin:0;">⚖️ Comparateur & Feuilleteur de BD</h2>
                <button type="button" id="btn-compare-big" class="btn" style="padding:4px 9px; font-size:11px; background:#1e293b; color:#38bdf8; border:1px solid #38bdf860;" onclick="toggleCompareLargeMode()">🔍 Grand format</button>
                <button type="button" id="btn-compare-loupe" class="btn" style="padding:4px 9px; font-size:11px; background:#1e293b; color:#f59e0b; border:1px solid #f59e0b60;" onclick="toggleCompareLoupe()" title="Déplacer une loupe synchronisée sur les 2 pages à la fois">🔎 Loupe synchro : OFF</button>
            </div>
            <button class="modal-close" onclick="closeModal('compare-modal')">&times;</button>
        </div>
        <div id="compare-diff-banner" style="display:none; background:#1c1917; border:1px solid #f59e0b60; border-radius:8px; padding:7px 12px; margin-bottom:10px; font-size:12px; color:#fde68a; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px;"></div>
        <div style="display:flex; gap:14px; overflow-y:auto; flex-wrap:wrap;" id="compare-sides-container">
            <div style="flex:1; min-width:280px; background:#0f172a; border:1px solid #334155; border-radius:8px; padding:12px; display:flex; flex-direction:column; gap:8px;" id="compare-side-0"></div>
            <div style="flex:1; min-width:280px; background:#0f172a; border:1px solid #334155; border-radius:8px; padding:12px; display:flex; flex-direction:column; gap:8px;" id="compare-side-1"></div>
        </div>
    </div>
</div>

<!-- Modal Scrapper & Classer vers F:\BD -->
<div class="modal-overlay" id="organize-modal" onclick="closeModal('organize-modal')">
    <div class="modal-content" onclick="event.stopPropagation()" style="max-width:680px; width:96%;">
        <div class="modal-hdr">
            <h2>🏷️ Scrapper & Classer vers F:\BD</h2>
            <button class="modal-close" onclick="closeModal('organize-modal')">&times;</button>
        </div>
        <div style="overflow-y:auto; max-height:76vh; display:flex; flex-direction:column; gap:10px;">
            <div style="display:flex; gap:12px; align-items:flex-start; flex-wrap:wrap;">
                <div style="display:flex; flex-direction:column; align-items:center; gap:5px; width:130px; flex-shrink:0;">
                    <img id="org-cover-img" src="" alt="Couverture" onclick="openOrganizeImagePreview()" title="Cliquer pour voir et feuilleter en grand" style="width:130px; height:175px; object-fit:contain; border-radius:6px; border:1px solid #475569; background:#020617; cursor:zoom-in;" onerror="this.style.display='none'">
                    <div id="org-pager-wrap" style="display:none; width:100%; flex-direction:column; gap:4px;">
                        <input type="range" id="org-page-slider" min="0" max="0" value="0" style="width:100%; accent-color:#38bdf8; cursor:pointer;" oninput="const l=document.getElementById('org-page-lbl'); if(l) l.innerText=(parseInt(this.value)+1)+'/'+orgTotalPages;" onchange="setOrganizePage(parseInt(this.value))" title="Parcourir la BD">
                        <div style="display:flex; align-items:center; justify-content:space-between; gap:4px;">
                            <button type="button" class="btn" id="org-prev-page" onclick="setOrganizePage(orgCurrentPage - 1)" style="padding:2px 6px; font-size:10px;">◀</button>
                            <span id="org-page-lbl" style="font-size:10px; color:#cbd5e1;">1/1</span>
                            <button type="button" class="btn" id="org-next-page" onclick="setOrganizePage(orgCurrentPage + 1)" style="padding:2px 6px; font-size:10px;">▶</button>
                        </div>
                    </div>
                </div>
                <div style="flex:1; min-width:220px; display:flex; flex-direction:column; gap:8px;">
                    <div id="org-source-label" style="font-size:12px; color:#94a3b8; word-break:break-all; background:#0f172a; padding:8px; border-radius:6px; border:1px solid #334155;"></div>
                    <div id="org-ci-badge" style="display:none; font-size:12px; padding:6px 10px; border-radius:6px;"></div>
                    <div style="display:flex; gap:8px; flex-wrap:wrap;">
                        <input type="text" id="org-scrape-query" placeholder="Terme de recherche..." style="flex:1; min-width:160px;">
                        <button class="btn btn-primary" id="org-scrape-btn" onclick="runBedethequeScrape()">🌐 Scrapper</button>
                    </div>
                    <div id="org-candidates-wrap" style="display:none; background:#0f172a; padding:6px 8px; border-radius:6px; border:1px solid #334155; font-size:12px;"></div>
                    <div id="org-dups-box" style="display:none; padding:6px 8px; border-radius:6px; font-size:12px;"></div>
                </div>
            </div>
            <div class="settings-grid" style="gap:8px;">
                <div class="form-label">Série :</div>
                <input type="text" id="org-series" oninput="updateOrganizePreview()">
                <div class="form-label">Tome :</div>
                <input type="number" id="org-tome" oninput="updateOrganizePreview()">
                <div class="form-label">Titre :</div>
                <input type="text" id="org-title" oninput="updateOrganizePreview()">
                <div class="form-label">Scénario / Auteur :</div>
                <input type="text" id="org-writer">
                <div class="form-label">Dessinateur :</div>
                <input type="text" id="org-penciller">
                <div class="form-label">Année / Éditeur :</div>
                <div style="display:flex; gap:6px; align-items:center;">
                    <input type="text" id="org-year" oninput="updateOrganizePreview()" placeholder="Année" style="width:70px; flex-shrink:0;">
                    <input type="text" id="org-publisher" placeholder="Éditeur" style="flex:1; min-width:0;">
                </div>
                <div class="form-label">URL :</div>
                <input type="text" id="org-url" placeholder="https://...">
                <div class="form-label">Sous-dossier F:\BD :</div>
                <select id="org-subfolder" onchange="updateOrganizePreview()" style="padding:6px 10px;border-radius:4px;border:1px solid #475569;background:#0f172a;color:white;width:100%;"></select>
            </div>
            <div>
                <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:4px; flex-wrap:wrap;">
                    <span style="font-size:12px; color:#cbd5e1; font-weight:600;">Résumé :</span>
                    <div id="org-reviews-nav" style="display:none; align-items:center; gap:6px; font-size:11px;"></div>
                </div>
                <textarea id="org-summary" rows="4" style="width:100%; padding:8px; border-radius:6px; border:1px solid #475569; background:#0f172a; color:white; font-size:12px; resize:vertical;"></textarea>
            </div>
            <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px; background:#0f172a; padding:8px 10px; border-radius:6px; border:1px solid #334155;">
                <div style="display:flex; gap:14px; flex-wrap:wrap; align-items:center;">
                    <label style="display:flex; align-items:center; gap:6px; font-size:12px; cursor:pointer;">
                        <input type="checkbox" id="org-write-ci" checked style="width:16px; height:16px; accent-color:#22c55e;">
                        Écrire ComicInfo.xml
                    </label>
                    <label id="org-convert-cbz-wrap" style="display:flex; align-items:center; gap:6px; font-size:12px; cursor:pointer;">
                        <input type="checkbox" id="org-convert-cbz" checked onchange="updateOrganizePreview()" style="width:16px; height:16px; accent-color:#38bdf8;">
                        Convertir CBR → CBZ
                    </label>
                </div>
                <div id="org-preview-path" style="font-size:11px; color:#38bdf8; word-break:break-all;"></div>
            </div>
            <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:4px; flex-wrap:wrap;">
                <button class="btn" onclick="closeModal('organize-modal')">Annuler</button>
                <button class="btn btn-primary" id="org-submit-btn" style="background:#22c55e; border-color:#16a34a;" onclick="submitOrganizeBD(false)">📦 Renommer & Déplacer</button>
                <button class="btn btn-primary" id="org-submit-next-btn" style="background:#0284c7; border-color:#0369a1;" onclick="submitOrganizeBD(true)">📦 Déplacer & Suivante ⏭️</button>
            </div>
        </div>
    </div>
</div>

<div id="tooltip"></div>


<script>
    const DATA = [];
    let toReadList = new Set();
    fetch('/api/list_to_read').then(r=>r.json()).then(items => {
        if(items) items.forEach(i => toReadList.add(i.filename));
    });
    const grid = document.getElementById('grid');
    const statusDiv = document.getElementById('scan-status');
    const btnScan = document.getElementById('btn-scan');
    let dlSocket = null;
    let currentFilter = 'ALL';
    let selected = new Set();

    let activeDownloadsCount = 0;
    let downloadsState = {};
    let downloadQueue = [];
    let selectedQueueIds = new Set();
    let scanHistory = [];
    let lastScanDate = null;
    let lastTotalBytes = 0;
    let currentSearchQuery = null;
    let searchSkipCount = 0;
    let currentWebSocket = null;
    let isScanning = false;
    let hasMoreResults = false;
    let autoScrollPaused = false;

    const lazyImgObserver = ('IntersectionObserver' in window) ? new IntersectionObserver((entries, observer) => {
        entries.forEach(entry => {
            if (!entry.isIntersecting) return;
            const img = entry.target;
            const src = img.dataset.src;
            if (src) {
                img.src = src;
                img.removeAttribute('data-src');
                if (img.complete) img.classList.add('loaded');
            }
            observer.unobserve(img);
        });
    }, { rootMargin: '350px 0px', threshold: 0.01 }) : null;

    function observeLazyImages(container) {
        if (!container || window._scrapConvertingCbz) return;
        const imgs = container.querySelectorAll('img.lazy-cover[data-src]');
        imgs.forEach(img => {
            if (lazyImgObserver) {
                lazyImgObserver.observe(img);
            } else {
                img.src = img.dataset.src;
                img.removeAttribute('data-src');
                img.classList.add('loaded');
            }
        });
    }

    const infiniteScrollObserver = ('IntersectionObserver' in window) ? new IntersectionObserver((entries) => {
        entries.forEach(entry => {
            if (!entry.isIntersecting) return;
            if (currentView !== 'scan' || isScanning || !hasMoreResults || autoScrollPaused) return;
            startDynamicScan(true, currentSearchQuery);
        });
    }, { rootMargin: '250px 0px', threshold: 0.01 }) : null;
    
    function showToast(message, type = 'info') {
        let toast = document.getElementById('app-toast');
        if (!toast) {
            toast = document.createElement('div');
            toast.id = 'app-toast';
            document.body.appendChild(toast);
        }
        let icon = 'ℹ️';
        let borderColor = 'rgba(56, 189, 248, 0.4)';
        let bg = '#0f172a';
        if (type === 'danger' || type === 'error') {
            icon = '🚫';
            borderColor = 'rgba(239, 68, 68, 0.5)';
            bg = '#1e1b2e';
        } else if (type === 'success') {
            icon = '✅';
            borderColor = 'rgba(34, 197, 94, 0.5)';
            bg = '#064e3b';
        } else if (type === 'warning') {
            icon = '⚠️';
            borderColor = 'rgba(245, 158, 11, 0.5)';
            bg = '#2a1e05';
        }
        toast.style.cssText = `
            position: fixed;
            bottom: 24px;
            right: 24px;
            padding: 12px 20px;
            border-radius: 8px;
            background: ${bg};
            color: #f8fafc;
            font-size: 13px;
            font-weight: 500;
            box-shadow: 0 10px 25px -5px rgba(0,0,0,0.5);
            border: 1px solid ${borderColor};
            z-index: 10000;
            display: flex;
            align-items: center;
            gap: 10px;
            transition: opacity 0.25s ease, transform 0.25s ease;
            opacity: 0;
            transform: translateY(12px);
            pointer-events: none;
        `;
        toast.innerHTML = `<span style="font-size:16px;">${icon}</span> <span>${message}</span>`;
        requestAnimationFrame(() => {
            toast.style.opacity = '1';
            toast.style.transform = 'translateY(0)';
        });
        if (window._toastTimeout) clearTimeout(window._toastTimeout);
        window._toastTimeout = setTimeout(() => {
            toast.style.opacity = '0';
            toast.style.transform = 'translateY(12px)';
        }, 4000);
    }

    function savePersistentQueue(silent = true) {
        const itemsToSave = [];
        const seenIds = new Set();
        
        // 1. Panier en attente
        downloadQueue.forEach(q => {
            if (!seenIds.has(q.message_id)) {
                itemsToSave.push({
                    message_id: q.message_id,
                    channel: q.channel,
                    filename: q.filename,
                    to_read: !!q.to_read
                });
                seenIds.add(q.message_id);
            }
        });

        // 2. Téléchargements en cours non terminés
        Object.keys(downloadsState).forEach(id => {
            const mid = parseInt(id);
            const ds = downloadsState[id];
            if (!seenIds.has(mid) && ds && !ds.status.includes('✅') && !ds.status.includes('❌') && !ds.status.startsWith('Erreur')) {
                itemsToSave.push({
                    message_id: mid,
                    channel: ds.channel || activeChannelId,
                    filename: ds.filename,
                    to_read: !!ds.to_read
                });
                seenIds.add(mid);
            }
        });

        fetch('/api/queue', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({queue: itemsToSave})
        }).then(r => r.json()).then(res => {
            if (!silent) {
                showToast(`💾 File sauvegardée (${itemsToSave.length} BD)`, 'success');
            }
        }).catch(err => {
            if (!silent) showToast(`Erreur lors de la sauvegarde de la file`, 'error');
        });
    }

    function loadPersistentQueue(notify = false) {
        fetch('/api/queue').then(r => r.json()).then(res => {
            const saved = res.queue || [];
            const activeServerIds = new Set((res.active_ids || []).map(id => parseInt(id)));
            const savedById = {};
            saved.forEach(s => { savedById[s.message_id] = s; });

            // 1. Détecter les téléchargements dans downloadsState devenus orphelins après un redémarrage du serveur
            let resumedCount = 0;
            Object.keys(downloadsState).forEach(id => {
                const mid = parseInt(id);
                const d = downloadsState[id];
                if (!d) return;
                const isDone = d.status.includes('✅') || d.status.includes('❌') || d.status.startsWith('Annulé') || d.status.startsWith('Erreur');
                if (!isDone && !activeServerIds.has(mid)) {
                    const fallback = savedById[mid] || {};
                    const ch = d.channel || fallback.channel || activeChannelId;
                    if (dlSocket && dlSocket.readyState === WebSocket.OPEN && ch) {
                        d.channel = ch;
                        d.status = 'En file d\'attente...';
                        d.current = 0;
                        d.startTime = null;
                        dlSocket.send(JSON.stringify({
                            action: "download",
                            message_id: mid,
                            channel: ch,
                            filename: d.filename || fallback.filename,
                            to_read: !!(d.to_read || fallback.to_read)
                        }));
                        resumedCount++;
                    } else {
                        delete downloadsState[id];
                    }
                }
            });

            // 2. Restaurer les éléments sauvegardés qui ne sont ni dans le panier ni en cours de téléchargement actif
            let addedCount = 0;
            if (saved.length > 0) {
                saved.forEach(s => {
                    const d = downloadsState[s.message_id];
                    const isFinishedOrInactive = !d || d.status.includes('✅') || d.status.includes('❌') || d.status.startsWith('Annulé') || d.status.startsWith('Erreur');
                    if (!downloadQueue.some(q => q.message_id === s.message_id) && isFinishedOrInactive) {
                        if (d) delete downloadsState[s.message_id];
                        downloadQueue.push({
                            message_id: s.message_id,
                            channel: s.channel,
                            filename: s.filename,
                            to_read: !!s.to_read
                        });
                        if (s.to_read) toReadList.add(s.filename);
                        addedCount++;
                    }
                });
            }

            if (resumedCount > 0 || addedCount > 0) {
                updateQueueIndicator();
                updateGlobalDownloadIndicator();
                renderQueueList();
                if (document.getElementById('downloads-modal').style.display === 'flex') {
                    renderDownloadsModal();
                }
                if (DATA.length > 0) renderGrid(DATA);
                if (resumedCount > 0) {
                    showToast(`🔄 <b>${resumedCount}</b> téléchargement(s) en attente relancé(s) sur le serveur`, 'success');
                } else if (notify && addedCount > 0) {
                    showToast(`📥 <b>${addedCount}</b> téléchargement(s) restauré(s) depuis la sauvegarde`, 'info');
                }
            } else if (notify) {
                if (saved.length > 0) {
                    showToast(`Toutes les BD sauvegardées sont déjà actives dans la file`, 'info');
                } else {
                    showToast(`Aucune file sauvegardée trouvée sur le disque`, 'info');
                }
            }
        }).catch(e => console.error("Erreur chargement file:", e));
    }

    function customConfirm(msg, showSaveOption = false) {
        return new Promise((resolve) => {
            const overlay = document.createElement('div');
            overlay.style.position = 'fixed';
            overlay.style.top = '0'; overlay.style.left = '0';
            overlay.style.width = '100vw'; overlay.style.height = '100vh';
            overlay.style.backgroundColor = 'rgba(0,0,0,0.7)';
            overlay.style.zIndex = '10000';
            overlay.style.display = 'flex';
            overlay.style.alignItems = 'center';
            overlay.style.justifyContent = 'center';
            
            const box = document.createElement('div');
            box.style.background = '#1e293b';
            box.style.border = '1px solid #475569';
            box.style.borderRadius = '8px';
            box.style.padding = '25px';
            box.style.maxWidth = '450px';
            box.style.color = 'white';
            box.style.textAlign = 'center';
            box.style.boxShadow = '0 10px 25px rgba(0,0,0,0.5)';
            
            const text = document.createElement('div');
            text.innerHTML = msg.replace(/\n/g, '<br>');
            text.style.marginBottom = '25px';
            text.style.lineHeight = '1.5';
            text.style.fontSize = '1.1rem';
            
            const btnWrap = document.createElement('div');
            btnWrap.style.display = 'flex';
            btnWrap.style.gap = '15px';
            btnWrap.style.justifyContent = 'center';
            btnWrap.style.flexDirection = showSaveOption ? 'column' : 'row';
            
            if (showSaveOption) {
                const btnSave = document.createElement('button');
                btnSave.className = 'btn';
                btnSave.style.background = '#22c55e';
                btnSave.style.color = 'white';
                btnSave.style.border = 'none';
                btnSave.style.padding = '10px 15px';
                btnSave.style.fontWeight = 'bold';
                btnSave.innerText = '✅ Valider et ajouter à la liste des téléchargements';
                btnSave.onclick = () => { document.body.removeChild(overlay); resolve('save'); };
                btnWrap.appendChild(btnSave);
            }
            
            const subWrap = document.createElement('div');
            subWrap.style.display = 'flex';
            subWrap.style.gap = '15px';
            subWrap.style.justifyContent = 'center';
            
            const btnOk = document.createElement('button');
            btnOk.className = 'btn';
            btnOk.style.background = '#ef4444';
            btnOk.style.color = 'white';
            btnOk.style.border = 'none';
            btnOk.innerText = showSaveOption ? 'Continuer sans garder' : 'Oui, continuer';
            btnOk.onclick = () => { document.body.removeChild(overlay); resolve('continue'); };
            
            const btnCancel = document.createElement('button');
            btnCancel.className = 'btn';
            btnCancel.style.background = '#64748b';
            btnCancel.style.color = 'white';
            btnCancel.style.border = 'none';
            btnCancel.innerText = 'Annuler';
            btnCancel.onclick = () => { document.body.removeChild(overlay); resolve('cancel'); };
            
            subWrap.appendChild(btnCancel);
            subWrap.appendChild(btnOk);
            btnWrap.appendChild(subWrap);
            box.appendChild(text);
            box.appendChild(btnWrap);
            overlay.appendChild(box);
            document.body.appendChild(overlay);
        });
    }

    function switchSearchMode(mode) {
        ['grid', 'tg', 'local'].forEach(m => {
            const tab = document.getElementById('tab-search-' + m);
            const pane = document.getElementById('pane-search-' + m);
            if (tab) tab.classList.toggle('active', m === mode);
            if (pane) pane.classList.toggle('active', m === mode);
        });
        if (mode === 'grid') {
            if (currentView !== 'scan') {
                currentView = 'scan';
                applyViewParams();
            }
            if (currentSearchQuery !== null) {
                currentSearchQuery = null;
                searchSkipCount = 0;
                if (lastChronoState) {
                    DATA.length = 0;
                    lastChronoState.data.forEach(item => DATA.push(item));
                    lastScanDate = lastChronoState.lastScanDate;
                    hasMoreResults = lastChronoState.hasMoreResults;
                    statusDiv.innerText = lastChronoState.statusText || 'Prêt.';
                    statusDiv.style.color = '#4ade80';
                    document.getElementById('btn-search-prev').style.display = 'none';
                    document.getElementById('btn-search-next').style.display = 'none';
                    if (lastScanDate) document.getElementById('btn-scan-next').style.display = 'inline-block';
                }
            }
            applyFilters();
            const el = document.getElementById('search');
            if (el) el.focus();
        } else if (mode === 'tg') {
            if (currentView !== 'scan') {
                currentView = 'scan';
                applyViewParams();
            }
            const el = document.getElementById('tg-search');
            if (el) el.focus();
        } else if (mode === 'local') {
            switchView('everything');
            const eGrid = document.getElementById('everything-grid');
            if (lastLocalResults && lastLocalResults.length > 0) {
                renderLocalResults();
            } else if (eGrid) {
                eGrid.innerHTML = "<div style='color:#94a3b8; padding:30px; text-align:center;'>🔍 Entrez un titre ci-dessus pour rechercher sur vos disques locaux (Everything).</div>";
            }
            const el = document.getElementById('local-search');
            if (el) el.focus();
        }
    }

    function switchDownloadsTab(tab) {
        const tabCart = document.getElementById('tab-dl-cart');
        const tabActive = document.getElementById('tab-dl-active');
        const colCart = document.getElementById('dl-col-cart');
        const colActive = document.getElementById('dl-col-active');
        if (tab === 'cart') {
            if (tabCart) tabCart.classList.add('active');
            if (tabActive) tabActive.classList.remove('active');
            if (colCart) colCart.classList.remove('mobile-hidden');
            if (colActive) colActive.classList.add('mobile-hidden');
        } else {
            if (tabCart) tabCart.classList.remove('active');
            if (tabActive) tabActive.classList.add('active');
            if (colCart) colCart.classList.add('mobile-hidden');
            if (colActive) colActive.classList.remove('mobile-hidden');
        }
    }

    function updateQueueIndicator() {
        const ind = document.getElementById('queue-indicator');
        const count = document.getElementById('modal-queue-count');
        const countMob = document.getElementById('modal-queue-count-mob');
        const btnStart = document.getElementById('btn-start-queue');
        const btnClear = document.getElementById('btn-clear-queue');
        const btnSelectAll = document.getElementById('btn-select-all-queue');
        const btnStartSel = document.getElementById('btn-start-selected-queue');

        // Nettoyer les IDs sélectionnés qui ne sont plus dans downloadQueue
        const validIds = new Set(downloadQueue.map(q => q.message_id));
        selectedQueueIds.forEach(id => {
            if (!validIds.has(id)) selectedQueueIds.delete(id);
        });
        
        if (downloadQueue.length > 0) {
            ind.innerHTML = `🛒 <b style="color:#38bdf8;">${downloadQueue.length}</b>`;
            ind.style.display = 'block';
            if(count) count.innerText = downloadQueue.length;
            if(countMob) countMob.innerText = downloadQueue.length;
            if(btnStart) btnStart.style.display = 'inline-block';
            if(btnClear) btnClear.style.display = 'inline-block';
            if(btnSelectAll) btnSelectAll.style.display = 'inline-block';
            if(btnStartSel) {
                if (selectedQueueIds.size > 0) {
                    btnStartSel.style.display = 'inline-block';
                    btnStartSel.innerText = `▶️ Lancer sélection (${selectedQueueIds.size})`;
                } else {
                    btnStartSel.style.display = 'none';
                }
            }
        } else {
            ind.innerHTML = `<span style="color:#94a3b8;">🛒 0</span>`;
            if(count) count.innerText = "0";
            if(countMob) countMob.innerText = "0";
            if(btnStart) btnStart.style.display = 'none';
            if(btnClear) btnClear.style.display = 'none';
            if(btnSelectAll) btnSelectAll.style.display = 'none';
            if(btnStartSel) btnStartSel.style.display = 'none';
        }
        if(document.getElementById('downloads-modal').style.display === 'flex') {
            renderQueueList();
        }
    }
    
    function clearSelection() {
        selected.forEach(id => {
            const item = DATA.find(d => d.message_id === id);
            if (item && toReadList.has(item.filename) && !downloadQueue.some(q => q.message_id === id)) {
                toReadList.delete(item.filename);
                const btn = document.getElementById('btn-read-' + id);
                if (btn) btn.classList.remove('pinned');
                const bRead = document.getElementById('badge-read-' + id);
                if (bRead) bRead.style.display = 'none';
            }
        });
        selected.clear();
    }


    let isQueuePaused = false;
    function toggleQueuePause() {
        isQueuePaused = !isQueuePaused;
        const btn = document.getElementById('btn-pause-queue');
        if(isQueuePaused) {
            btn.innerText = '▶️ Reprendre';
            btn.style.background = '#3b82f6';
        } else {
            btn.innerText = '⏸️ Pause';
            btn.style.background = '#f59e0b';
        }
        if (dlSocket && dlSocket.readyState === WebSocket.OPEN) {
            dlSocket.send(JSON.stringify({action: "pause_queue", pause: isQueuePaused}));
        }
    }

    function clearQueue() {
        downloadQueue.forEach(q => {
            if (q.to_read && toReadList.has(q.filename)) {
                toReadList.delete(q.filename);
            }
        });
        downloadQueue = [];
        updateQueueIndicator();
        renderQueueList();
        savePersistentQueue(true);
        renderGrid(DATA);
    }

    function setNavigationDisabled(disabled) {
        document.getElementById('btn-scan').disabled = disabled;
        document.getElementById('btn-search-main').disabled = disabled;
        document.getElementById('btn-scan-prev').disabled = disabled;
        document.getElementById('btn-scan-next').disabled = disabled;
        document.getElementById('btn-search-prev').disabled = disabled;
        document.getElementById('btn-search-next').disabled = disabled;
    }
    
    // Speed tracking
    setInterval(() => {
        let currentTotalBytes = 0;
        let isDownloading = false;
        Object.values(downloadsState).forEach(d => {
            if (d.status === 'Préparation...' || d.status === 'En cours') isDownloading = true; // Wait, we don't set "En cours"
            if (d.current) {
                currentTotalBytes += d.current;
                if(d.status !== "Terminé ✅" && d.status !== "Annulé ❌" && !d.status.startsWith("Erreur")) isDownloading = true;
            }
        });
        
        const speedSpan = document.getElementById('dl-speed');
        if (isDownloading && lastTotalBytes > 0 && currentTotalBytes >= lastTotalBytes) {
            const bytesPerSec = currentTotalBytes - lastTotalBytes;
            if (bytesPerSec > 1024 * 1024) {
                speedSpan.innerText = `(${(bytesPerSec / 1024 / 1024).toFixed(1)} Mo/s)`;
            } else if (bytesPerSec > 1024) {
                speedSpan.innerText = `(${(bytesPerSec / 1024).toFixed(0)} Ko/s)`;
            } else {
                speedSpan.innerText = `(${bytesPerSec} o/s)`;
            }
        } else {
            speedSpan.innerText = '';
        }
        lastTotalBytes = currentTotalBytes;
    }, 1000);

    function renderDownloadsModal() {
        renderQueueList();
        const list = document.getElementById('downloads-list');
        list.innerHTML = '';
        const keys = Object.keys(downloadsState);
        if(keys.length === 0) {
            list.innerHTML = '<div class="help-text">Aucun téléchargement.</div>';
            return;
        }
        updateGlobalETA();
        keys.forEach(id => {
            const d = downloadsState[id];
            const div = document.createElement('div');
            div.style.cssText = 'background:#0f172a; padding:10px; border-radius:6px; border:1px solid #334155; font-size:12px; display:flex; justify-content:space-between; align-items:center;';
            
            const isPaused = d.status.includes('pause');
            const isFinished = d.status.includes('✅');
            const isCancelled = d.status.startsWith('Annulé');
            const isError = d.status.startsWith('Erreur');
            const isActive = !isFinished && !isCancelled && !isError;
            
            let progText = '';
            let progWidth = '0%';
            let etaSingle = '';
            if(d.total) {
                progText = `${(d.current/1024/1024).toFixed(1)} / ${(d.total/1024/1024).toFixed(1)} Mo`;
                progWidth = `${(d.current/d.total)*100}%`;
                if (isActive && !isPaused && d.current > 0) {
                    const remBytes = d.total - d.current;
                    const sec = remBytes / (currentMeasuredSpeed > 50000 ? currentMeasuredSpeed : 500 * 1024);
                    etaSingle = ` (reste ~${formatDuration(sec)})`;
                }
            }
            
            const info = document.createElement('div');
            info.style.flexGrow = '1';
            info.innerHTML = `
                <div style="font-weight:bold; margin-bottom:4px; color:#e2e8f0;">${d.filename}</div>
                <div style="color:${isError ? '#ef4444' : isPaused ? '#f59e0b' : '#94a3b8'}; font-size:11px;">
                    Statut : <span style="color:${isError ? '#ef4444' : isPaused ? '#f59e0b' : '#38bdf8'}; font-weight:600;">${d.status}</span> ${progText}${etaSingle}
                </div>
                <div style="width:100%; background:#1e293b; height:4px; border-radius:2px; margin-top:4px;">
                    <div style="width:${progWidth}; background:${isError ? '#ef4444' : isPaused ? '#f59e0b' : '#38bdf8'}; height:100%; border-radius:2px; transition:width 0.2s;"></div>
                </div>
            `;
            
            const btnWrap = document.createElement('div');
            btnWrap.style.display = 'flex';
            btnWrap.style.gap = '5px';
            btnWrap.style.marginLeft = '15px';

            if (isActive) {
                const btnBackToCart = document.createElement('button');
                btnBackToCart.className = 'btn';
                btnBackToCart.style.cssText = 'background:#3b82f6; color:white; border:none; padding:4px 8px; cursor:pointer; font-size:11px;';
                btnBackToCart.innerText = '⬅️';
                btnBackToCart.title = 'Annuler et remettre dans la liste À télécharger';
                btnBackToCart.onclick = () => returnSingleDownloadToQueue(id);
                btnWrap.appendChild(btnBackToCart);

                if (isPaused) {
                    const btnResume = document.createElement('button');
                    btnResume.className = 'btn';
                    btnResume.style.cssText = 'background:#0284c7; color:white; border:none; padding:4px 8px; cursor:pointer; font-size:11px;';
                    btnResume.innerText = '▶️';
                    btnResume.title = 'Reprendre ce téléchargement';
                    btnResume.onclick = () => resumeDownload(id);
                    btnWrap.appendChild(btnResume);
                } else {
                    const btnPause = document.createElement('button');
                    btnPause.className = 'btn';
                    btnPause.style.cssText = 'background:#f59e0b; color:white; border:none; padding:4px 8px; cursor:pointer; font-size:11px;';
                    btnPause.innerText = '⏸️';
                    btnPause.title = 'Mettre en pause';
                    btnPause.onclick = () => pauseDownload(id);
                    btnWrap.appendChild(btnPause);
                }
            }

            const btnCancel = document.createElement('button');
            btnCancel.className = 'btn';
            btnCancel.style.cssText = 'background:#ef4444; color:white; border:none; padding:4px 8px; cursor:pointer; font-size: 11px;';
            btnCancel.innerText = '✕';
            btnCancel.onclick = () => {
                if (d.status.startsWith('Erreur') || d.status === 'Terminé ✅' || d.status.startsWith('Annulé')) {
                    delete downloadsState[id];
                    renderDownloadsModal();
                } else {
                    cancelDownload(id);
                }
            };
            
            if(d.status === 'Terminé ✅' || d.status.startsWith('Annulé')) {
                btnCancel.style.display = 'none';
            } else if (d.status.startsWith('Erreur')) {
                const btnRetry = document.createElement('button');
                btnRetry.className = 'btn';
                btnRetry.style.cssText = 'background:#f59e0b; color:white; border:none; padding:4px 8px; cursor:pointer; font-size: 11px;';
                btnRetry.innerText = '🔄';
                btnRetry.title = 'Recommencer';
                btnRetry.onclick = () => retryDownload(id);
                btnWrap.appendChild(btnRetry);
                btnCancel.title = 'Effacer';
            }
            
            btnWrap.appendChild(btnCancel);
            
            div.appendChild(info);
            div.appendChild(btnWrap);
            list.appendChild(div);
        });
    }

    function retryDownload(id) {
        const d = downloadsState[id];
        if(!d) return;
        d.status = 'En file d\'attente...';
        d.current = 0;
        d.total = 0;
        if(dlSocket && dlSocket.readyState === WebSocket.OPEN) {
            activeDownloadsCount++;
            updateGlobalDownloadIndicator();
            dlSocket.send(JSON.stringify({
                action: "download",
                message_id: parseInt(id),
                channel: d.channel,
                filename: d.filename,
                to_read: d.to_read || false
            }));
        }
        renderDownloadsModal();
    }

    function cancelDownload(id) {
        if(dlSocket && dlSocket.readyState === WebSocket.OPEN) {
            dlSocket.send(JSON.stringify({action: "cancel", message_id: parseInt(id)}));
        }
    }
    
    
    let currentMeasuredSpeed = 500 * 1024;
    let isAllDownloadsPaused = false;

    function formatDuration(sec) {
        if (sec <= 0 || isNaN(sec)) return "quelques secondes";
        const m = Math.floor(sec / 60);
        const s = Math.floor(sec % 60);
        if (m === 0) return `${s}s`;
        if (m >= 60) {
            const h = Math.floor(m / 60);
            const remM = m % 60;
            return `${h}h ${remM}m`;
        }
        return `${m}m ${s < 10 ? '0' : ''}${s}s`;
    }

    function updateGlobalETA() {
        let totalRemainingBytes = 0;
        let activeOrQueuedCount = 0;
        
        Object.keys(downloadsState).forEach(id => {
            const d = downloadsState[id];
            if (d && !d.status.includes('✅') && !d.status.startsWith('Annulé') && !d.status.startsWith('Erreur')) {
                activeOrQueuedCount++;
                if (d.total && d.total > 0) {
                    totalRemainingBytes += Math.max(0, d.total - d.current);
                } else {
                    totalRemainingBytes += 50 * 1024 * 1024;
                }
            }
        });
        
        downloadQueue.forEach(q => {
            activeOrQueuedCount++;
            const item = DATA.find(d => d.message_id === q.message_id);
            if (item && item.file_size) totalRemainingBytes += item.file_size;
            else totalRemainingBytes += 50 * 1024 * 1024;
        });
        
        const banner = document.getElementById('dl-global-eta-banner');
        const textEl = document.getElementById('dl-global-eta-text');
        if (!banner || !textEl) return;
        
        if (activeOrQueuedCount === 0 || totalRemainingBytes === 0) {
            banner.style.display = 'none';
            return;
        }
        
        banner.style.display = 'block';
        const speed = (currentMeasuredSpeed > 50000) ? currentMeasuredSpeed : (500 * 1024);
        const totalSec = totalRemainingBytes / speed;
        const remMo = (totalRemainingBytes / 1024 / 1024).toFixed(1);
        
        textEl.innerHTML = `Temps restant estimé : <strong>~${formatDuration(totalSec)}</strong> (${remMo} Mo restants sur ${activeOrQueuedCount} fichier(s) à ~${(speed/1024).toFixed(0)} Ko/s)`;
    }

    function toggleAllDownloadsPause() {
        isAllDownloadsPaused = !isAllDownloadsPaused;
        const btn = document.getElementById('btn-pause-all-dl');
        if (btn) {
            btn.innerText = isAllDownloadsPaused ? '▶️ Tout reprendre' : '⏸️ Tout suspendre';
            btn.style.background = isAllDownloadsPaused ? '#0284c7' : '#f59e0b';
        }
        if (dlSocket && dlSocket.readyState === WebSocket.OPEN) {
            dlSocket.send(JSON.stringify({
                action: isAllDownloadsPaused ? "pause_all" : "resume_all"
            }));
        }
        Object.keys(downloadsState).forEach(id => {
            const d = downloadsState[id];
            if (d && !d.status.includes('✅') && !d.status.startsWith('Annulé') && !d.status.startsWith('Erreur')) {
                d.status = isAllDownloadsPaused ? 'En pause ⏸️' : 'Téléchargement...';
            }
        });
        renderDownloadsModal();
    }
    
    function pauseDownload(id) {
        if (downloadsState[id]) {
            downloadsState[id].status = 'En pause ⏸️';
        }
        if (dlSocket && dlSocket.readyState === WebSocket.OPEN) {
            dlSocket.send(JSON.stringify({
                action: "pause_one",
                message_id: parseInt(id)
            }));
        }
        renderDownloadsModal();
    }
    
    function resumeDownload(id) {
        if (downloadsState[id]) {
            downloadsState[id].status = 'Téléchargement...';
        }
        if (dlSocket && dlSocket.readyState === WebSocket.OPEN) {
            dlSocket.send(JSON.stringify({
                action: "resume_one",
                message_id: parseInt(id)
            }));
        }
        renderDownloadsModal();
    }

    function cancelAllDownloads() {
        Object.keys(downloadsState).forEach(id => {
            if(!downloadsState[id].status.includes('✅') && !downloadsState[id].status.includes('❌')) {
                cancelDownload(id);
            }
        });
    }

    function returnSingleDownloadToQueue(id) {
        const mid = parseInt(id);
        const d = downloadsState[id];
        if (!d) return;
        if (!downloadQueue.some(q => q.message_id === mid)) {
            downloadQueue.unshift({
                message_id: mid,
                channel: d.channel || activeChannelId,
                filename: d.filename,
                to_read: !!d.to_read
            });
        }
        delete downloadsState[id];
        activeDownloadsCount = Math.max(0, activeDownloadsCount - 1);
        if (dlSocket && dlSocket.readyState === WebSocket.OPEN) {
            dlSocket.send(JSON.stringify({action: "return_to_cart", message_id: mid}));
        }
        updateQueueIndicator();
        updateGlobalDownloadIndicator();
        savePersistentQueue(true);
        renderDownloadsModal();
        if (DATA.length > 0) renderGrid(DATA);
    }

    function returnWaitingDownloadsToQueue() {
        let movedCount = 0;
        const idsToMove = [];
        Object.keys(downloadsState).forEach(id => {
            const d = downloadsState[id];
            if (d && (d.status.includes("attente") || d.status.includes("pause"))) {
                idsToMove.push(id);
            }
        });
        if (idsToMove.length === 0) {
            // S'il n'y a pas d'éléments uniquement en attente, remettre tous les actifs non terminés
            Object.keys(downloadsState).forEach(id => {
                const d = downloadsState[id];
                if (d && !d.status.includes('✅') && !d.status.includes('❌') && !d.status.startsWith('Annulé') && !d.status.startsWith('Erreur')) {
                    idsToMove.push(id);
                }
            });
        }
        idsToMove.forEach(id => {
            const mid = parseInt(id);
            const d = downloadsState[id];
            if (!d) return;
            if (!downloadQueue.some(q => q.message_id === mid)) {
                downloadQueue.push({
                    message_id: mid,
                    channel: d.channel || activeChannelId,
                    filename: d.filename,
                    to_read: !!d.to_read
                });
            }
            delete downloadsState[id];
            activeDownloadsCount = Math.max(0, activeDownloadsCount - 1);
            if (dlSocket && dlSocket.readyState === WebSocket.OPEN) {
                dlSocket.send(JSON.stringify({action: "return_to_cart", message_id: mid}));
            }
            movedCount++;
        });
        if (movedCount > 0) {
            updateQueueIndicator();
            updateGlobalDownloadIndicator();
            savePersistentQueue(true);
            renderDownloadsModal();
            if (DATA.length > 0) renderGrid(DATA);
            showToast(`⬅️ <b>${movedCount}</b> BD remise(s) dans "À télécharger"`, 'info');
        } else {
            showToast(`Aucun téléchargement en attente à remettre au panier`, 'info');
        }
    }

    // Connecter WebSocket Download (Update)
    function initDownloadSocket() {
        dlSocket = new WebSocket(`ws://${window.location.host}/api/downloads_ws`);
        dlSocket.onopen = function() {
            loadPersistentQueue(false);
        };
        dlSocket.onmessage = function(event) {
            const msg = JSON.parse(event.data);
            if (msg.type === "pause_state") {
                isAllDownloadsPaused = !!msg.paused;
                const btn = document.getElementById('btn-pause-all-dl');
                if (btn) {
                    btn.innerText = isAllDownloadsPaused ? '▶️ Tout reprendre' : '⏸️ Tout suspendre';
                    btn.style.background = isAllDownloadsPaused ? '#0284c7' : '#f59e0b';
                }
                return;
            }
            if (msg.type === "returned_to_cart") {
                return;
            }
            if(!downloadsState[msg.message_id]) downloadsState[msg.message_id] = {filename: msg.filename || 'Fichier inconnu', channel: msg.channel || activeChannelId, to_read: !!msg.to_read, status: 'En file d\'attente', current:0, total:0};
            
            if (msg.type === "status") {
                downloadsState[msg.message_id].status = msg.status;
                if (msg.filename) downloadsState[msg.message_id].filename = msg.filename;
                
                if (msg.status === "Terminé ✅" || msg.status.startsWith("Erreur") || msg.status.startsWith("Annulé")) {
                    activeDownloadsCount--;
                    if(activeDownloadsCount < 0) activeDownloadsCount = 0;
                    updateGlobalDownloadIndicator();
                    if (!msg.status.startsWith("Erreur")) {
                        // Clean up state after 10 seconds if done to prevent memory leak
                        setTimeout(() => { 
                            if(downloadsState[msg.message_id] && !downloadsState[msg.message_id].status.startsWith("Erreur")) {
                                delete downloadsState[msg.message_id]; 
                                if(document.getElementById('downloads-modal').style.display === 'flex') renderDownloadsModal();
                            }
                        }, 10000);
                    }
                    
                    // Hide progress bar on the card
                    const container = document.getElementById(`dl-container-${msg.message_id}`);
                    if (container) {
                        setTimeout(() => { container.style.display = 'none'; }, 2000); // Hide after 2s
                    }
                }
                const statusEl = document.getElementById(`dl-status-${msg.message_id}`);
                if (statusEl) {
                    statusEl.innerText = msg.status;
                    statusEl.style.display = 'block';
                }
                if(document.getElementById('downloads-modal').style.display === 'flex') renderDownloadsModal();
                

            } else if (msg.type === "progress") {
                const d = downloadsState[msg.message_id];
                if (d) {
                    if (!d.startTime) d.startTime = Date.now();
                    d.current = msg.current;
                    d.total = msg.total;
                    
                    const elapsedSec = (Date.now() - d.startTime) / 1000;
                    if (elapsedSec > 1 && d.current > 0) {
                        currentMeasuredSpeed = d.current / elapsedSec;
                        const spEl = document.getElementById('dl-speed');
                        if (spEl) spEl.innerText = `(${(currentMeasuredSpeed/1024).toFixed(0)} Ko/s)`;
                    }
                    
                    const bar = document.getElementById(`dl-progress-${msg.message_id}`);
                    const container = document.getElementById(`dl-container-${msg.message_id}`);
                    const statusEl = document.getElementById(`dl-status-${msg.message_id}`);
                    if (bar && container) {
                        container.style.display = 'block';
                        const percent = (msg.current / msg.total) * 100;
                        bar.style.width = percent + '%';
                        if (statusEl) {
                            let etaText = '';
                            if (currentMeasuredSpeed > 0) {
                                const rem = (msg.total - msg.current) / currentMeasuredSpeed;
                                etaText = ` - reste ~${formatDuration(rem)}`;
                            }
                            statusEl.innerText = `${(msg.current/1024/1024).toFixed(1)} / ${(msg.total/1024/1024).toFixed(1)} Mo${etaText}`;
                            statusEl.style.display = 'block';
                        }
                    }
                }
                updateGlobalETA();
                if(document.getElementById('downloads-modal').style.display === 'flex') renderDownloadsModal();
            }
        };
        dlSocket.onclose = () => setTimeout(initDownloadSocket, 2000);
    }

    initDownloadSocket();
    loadPersistentQueue(false);
    updateExclusionsCount();

    let appConfig = {};
    let channelsList = [];
    let activeChannelId = null;


    function formatFr(dateStr) {
        if(!dateStr) return "";
        let clean = dateStr;
        if (clean.includes('T')) clean = clean.split('T')[0];
        else if (clean.includes(' ')) clean = clean.split(' ')[0];
        const parts = clean.split('-');
        if(parts.length === 3) return `${parts[2]}/${parts[1]}/${parts[0]}`;
        return clean;
    }

    function openHeaderDatePicker() {
        const inp = document.getElementById('header-channel-date');
        if (!inp) return;
        if (inp.showPicker) {
            try { inp.showPicker(); return; } catch(e) {}
        }
        inp.style.opacity = '1';
        inp.style.position = 'static';
        inp.style.width = 'auto';
        inp.style.height = 'auto';
        inp.focus();
    }

    function updateDateDisplay(dateStr) {
        let clean = dateStr || "";
        if (clean.includes('T')) clean = clean.split('T')[0];
        else if (clean.includes(' ')) clean = clean.split(' ')[0];
        
        const hDate = document.getElementById('header-channel-date');
        const disp = document.getElementById('header-channel-date-display');
        const titleDate = document.getElementById('title-scan-date');
        
        if (hDate && hDate.value !== clean) hDate.value = clean;
        if (disp) disp.innerText = clean ? formatFr(clean) : '--/--/----';
        if (titleDate) titleDate.innerText = clean ? `[${formatFr(clean)}]` : '';
    }

    function renderSettingsChannelsList() {
        const list = document.getElementById('settings-channels-list');
        if (!list) return;
        if (!channelsList || channelsList.length === 0) {
            list.innerHTML = '<div class="help-text" style="text-align:center; padding:10px;">Aucun canal configuré. Ajoutez-en un ci-dessous.</div>';
            return;
        }
        
        list.innerHTML = channelsList.map(ch => {
            const isActive = (ch.id === activeChannelId);
            let sDate = ch.start_date || "";
            if (sDate.includes('T')) sDate = sDate.split('T')[0];
            else if (sDate.includes(' ')) sDate = sDate.split(' ')[0];
            
            return `<div style="display:flex; align-items:center; justify-content:space-between; background:#1e293b; padding:8px 12px; border-radius:6px; border:1px solid ${isActive ? '#38bdf8' : '#334155'}; gap:10px; flex-wrap:wrap;">
                <div style="display:flex; align-items:center; gap:10px; flex:1; min-width:200px;">
                    <button class="btn" style="padding:3px 8px; font-size:11px; ${isActive ? 'background:#0284c7; color:white; font-weight:bold;' : 'background:#334155; color:#94a3b8;'}" onclick="changeActiveChannel(${ch.id})" title="Définir comme canal actif">${isActive ? 'Actif ★' : 'Activer'}</button>
                    <div style="display:flex; flex-direction:column;">
                        <span style="font-weight:600; color:white; font-size:13px;">${ch.name}</span>
                        <span style="color:#64748b; font-size:11px;">ID: ${ch.id}</span>
                    </div>
                </div>
                
                <div style="display:flex; align-items:center; gap:8px;">
                    <label style="font-size:11px; color:#94a3b8;">Date de départ :</label>
                    <input type="date" value="${sDate}" onchange="updateChannelDate(${ch.id}, this.value)" style="padding:4px 8px; border-radius:4px; border:1px solid #475569; background:#0f172a; color:white; font-size:12px; width:130px;" title="Changer la date de départ pour ce canal">
                    <button class="btn" style="background:#ef4444; color:white; border:none; padding:4px 8px; font-size:11px; cursor:pointer;" onclick="removeChannel(${ch.id})" title="Supprimer ce canal">🗑️</button>
                </div>
            </div>`;
        }).join('');
    }

    function onHeaderDateChange(newVal) {
        if (!activeChannelId) return;
        updateChannelDate(activeChannelId, newVal);
    }

    function updateChannelDate(chId, newDate) {
        if (!appConfig.channel_start_dates) appConfig.channel_start_dates = {};
        appConfig.channel_start_dates[chId.toString()] = newDate;
        
        const ch = channelsList.find(c => c.id === chId);
        if (ch) ch.start_date = newDate;
        
        if (chId === activeChannelId) {
            lastScanDate = newDate || null;
            updateDateDisplay(newDate);
        }
        
        renderSettingsChannelsList();
        
        fetch('/api/config', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                start_date: (chId === activeChannelId) ? newDate : (appConfig.start_date || ""),
                active_channel: activeChannelId,
                channel_start_dates: appConfig.channel_start_dates
            })
        });
    }

    async function addNewChannel() {
        const idInput = document.getElementById('new-channel-id');
        const dateInput = document.getElementById('new-channel-date');
        let rawVal = idInput.value.trim();
        if (!rawVal) return;
        
        let chId = parseInt(rawVal);
        if (isNaN(chId)) {
            showToast("Veuillez saisir un identifiant numérique valide pour le canal (ex: -1001774120183)", "warning");
            return;
        }
        
        if (channelsList.some(c => c.id === chId)) {
            showToast("Ce canal est déjà présent dans la liste.", "warning");
            return;
        }
        
        const initDate = dateInput.value || "";
        if (!appConfig.channels) appConfig.channels = [];
        appConfig.channels.push(chId);
        
        if (!appConfig.channel_start_dates) appConfig.channel_start_dates = {};
        appConfig.channel_start_dates[chId.toString()] = initDate;
        
        idInput.value = "";
        dateInput.value = "";
        
        await fetch('/api/config', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                channels: appConfig.channels,
                channel_start_dates: appConfig.channel_start_dates
            })
        });
        
        loadChannelsAndConfig();
    }

    async function removeChannel(chId) {
        if (!confirm("Voulez-vous vraiment supprimer ce canal de la liste ?")) return;
        
        appConfig.channels = (appConfig.channels || []).filter(id => id !== chId);
        if (appConfig.channel_start_dates) {
            delete appConfig.channel_start_dates[chId.toString()];
        }
        
        if (activeChannelId === chId) {
            activeChannelId = appConfig.channels.length > 0 ? appConfig.channels[0] : null;
        }
        
        await fetch('/api/config', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                channels: appConfig.channels,
                active_channel: activeChannelId,
                channel_start_dates: appConfig.channel_start_dates
            })
        });
        
        loadChannelsAndConfig();
    }

    function loadChannelsAndConfig() {
        fetch('/api/channels_list').then(r=>r.json()).then(data => {
            channelsList = data.channels || [];
            activeChannelId = data.active_channel || (channelsList[0] ? channelsList[0].id : null);
            
            const hSelect = document.getElementById('header-channel-select');
            if (hSelect) hSelect.innerHTML = '';
            
            channelsList.forEach(ch => {
                const opt1 = document.createElement('option');
                opt1.value = ch.id;
                opt1.innerText = ch.name;
                if (ch.id === activeChannelId) opt1.selected = true;
                if (hSelect) hSelect.appendChild(opt1);
            });
            
            const currentCh = channelsList.find(c => c.id === activeChannelId);
            const sDate = currentCh ? currentCh.start_date : "";
            lastScanDate = sDate || null;
            updateDateDisplay(sDate);
            renderSettingsChannelsList();
        });

        fetch('/api/config').then(r=>r.json()).then(c => {
            appConfig = c;
            if(c.filename_filter) document.getElementById('filename_filter').value = c.filename_filter.join(', ');
            if(c.bd_search_paths) document.getElementById('bd_search_paths').value = c.bd_search_paths.join(', ');
            if(c.download_concurrency) document.getElementById('download_concurrency').value = c.download_concurrency;
            if(c.max_gallery_size) document.getElementById('max_gallery_size').value = c.max_gallery_size;
            if(c.fuzzy_threshold_duplicate) document.getElementById('fuzzy_threshold_duplicate').value = c.fuzzy_threshold_duplicate;
            if(c.fuzzy_threshold_review) document.getElementById('fuzzy_threshold_review').value = c.fuzzy_threshold_review;
            if(document.getElementById('komga_enabled')) document.getElementById('komga_enabled').checked = !!c.komga_enabled;
            if(document.getElementById('komga_url')) document.getElementById('komga_url').value = c.komga_url || 'http://127.0.0.1:25600';
            if(document.getElementById('komga_api_key')) document.getElementById('komga_api_key').value = c.komga_api_key || '';
            if(document.getElementById('komga_username')) document.getElementById('komga_username').value = c.komga_username || '';
            if(document.getElementById('komga_password')) document.getElementById('komga_password').value = c.komga_password || '';
            if(document.getElementById('library_root')) document.getElementById('library_root').value = c.library_root || 'F:\\BD';
            if(document.getElementById('groq_api_key')) document.getElementById('groq_api_key').value = c.groq_api_key || '';
        });
    }

    loadChannelsAndConfig();

    async function changeActiveChannel(newChannelId) {
        if (newChannelId === activeChannelId) return;
        if (selected.size > 0) {
            addToQueueFromSelection();
        }
        
        activeChannelId = newChannelId;
        if (document.getElementById('header-channel-select')) document.getElementById('header-channel-select').value = activeChannelId;
        
        const ch = channelsList.find(c => c.id === activeChannelId);
        let sDate = (ch && ch.start_date) ? ch.start_date : "";
        if (sDate.includes('T')) sDate = sDate.split('T')[0];
        else if (sDate.includes(' ')) sDate = sDate.split(' ')[0];
        
        updateDateDisplay(sDate);
        lastScanDate = sDate || null;
        renderSettingsChannelsList();
        
        // Nettoyer la vue pour le nouveau canal
        grid.innerHTML = "";
        DATA.length = 0;
        scanHistory = [];
        statusDiv.innerText = `Canal actif : ${ch ? ch.name : activeChannelId}`;
        statusDiv.style.color = "#38bdf8";
        
        document.getElementById('btn-scan-prev').style.display = 'none';
        document.getElementById('btn-scan-next').style.display = 'none';
        document.getElementById('btn-search-prev').style.display = 'none';
        document.getElementById('btn-search-next').style.display = 'none';
        
        updateCounter(0);
        
        fetch('/api/config', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ active_channel: activeChannelId })
        });
    }

    function updateConfig() {
        const filterStr = document.getElementById('filename_filter').value;
        const filter = filterStr ? filterStr.split(',').map(s => s.trim()).filter(s => s) : [];
        const bdPathsStr = document.getElementById('bd_search_paths').value;
        const bdPaths = bdPathsStr ? bdPathsStr.split(',').map(s => s.trim()).filter(s => s) : [];
        const concurrency = parseInt(document.getElementById('download_concurrency').value) || 5;
        const maxGal = parseInt(document.getElementById('max_gallery_size').value) || 50;
        const threshDup = parseInt(document.getElementById('fuzzy_threshold_duplicate').value) || 85;
        const threshRev = parseInt(document.getElementById('fuzzy_threshold_review').value) || 50;
        
        fetch('/api/config', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                active_channel: activeChannelId,
                channel_start_dates: appConfig.channel_start_dates,
                filename_filter: filter,
                download_concurrency: concurrency,
                max_gallery_size: maxGal,
                fuzzy_threshold_duplicate: threshDup,
                fuzzy_threshold_review: threshRev,
                channels: appConfig.channels,
                bd_search_paths: bdPaths,
                komga_enabled: document.getElementById('komga_enabled')?.checked || false,
                komga_url: document.getElementById('komga_url')?.value.trim() || 'http://127.0.0.1:25600',
                komga_api_key: document.getElementById('komga_api_key')?.value.trim() || '',
                komga_username: document.getElementById('komga_username')?.value.trim() || '',
                komga_password: document.getElementById('komga_password')?.value || '',
                library_root: document.getElementById('library_root')?.value.trim() || 'F:\\BD',
                groq_api_key: document.getElementById('groq_api_key')?.value.trim() || ''
            })
        });
    }

    async function testKomgaConnection() {
        const payload = {
            komga_url: document.getElementById('komga_url')?.value.trim() || 'http://127.0.0.1:25600',
            komga_api_key: document.getElementById('komga_api_key')?.value.trim() || '',
            komga_username: document.getElementById('komga_username')?.value.trim() || '',
            komga_password: document.getElementById('komga_password')?.value || ''
        };
        const r = await fetch('/api/komga/test', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(payload)
        });
        const res = await r.json();
        if (res.ok) {
            showToast(`✅ Komga connecté (${res.libraries} bibliothèque(s) : ${(res.names || []).join(', ')})`, 'success');
        } else {
            showToast(`❌ Komga : ${res.error || 'Erreur'}`, 'error');
        }
    }

    /* Utilitaires UI */
    function setZoom(v) { document.documentElement.style.setProperty('--card-w', v+'px'); }

    const tt = document.getElementById('tooltip');
    document.addEventListener('mousemove', e => {
      if (tt.style.display==='block') {
        tt.style.left = Math.min(e.clientX+14, window.innerWidth-460)+'px';
        tt.style.top  = (e.clientY+14)+'px';
      }
    });
    function showTip(text) { tt.textContent=text; tt.style.display='block'; }
    function hideTip()     { tt.style.display='none'; }

    function extractTitle(filename) {
      let n = filename.replace(/\.(cbz|cbr|pdf)$/i,'').replace(/_/g,' ');
      // Supprimer ce qui est entre parenthèses et crochets
      n = n.replace(/\([^)]*\)/g, ' ').replace(/\[[^\]]*\]/g, ' ');
      // Supprimer les tomes / OS / HS / années
      n = n.replace(/\s*(T\d+|Tome\s*\d+|Vol\s*\d+|\bOS\b|\bHS\b|\bO\s+S\b|\bO\.?S\.?\b|\d{4}).*$/i, '');
      // Supprimer les sous-titres après tiret
      n = n.split(/\s+[-–—]\s+/)[0];
      // Supprimer les éditeurs courants à la fin si présents
      n = n.replace(/\b(Dargaud|Dupuis|Glénat|Glenat|Soleil|Delcourt|Le Lombard|Lombard|Casterman|Bamboo|Futuropolis|Ankama|Paquet|Urban|Panini)\b.*$/i, '');
      return n.trim();
    }
    function bdtUrl(filename) {
      var title = extractTitle(filename);
      if (!title || title.length < 2) return null;
      return 'https://www.google.com/search?q=' + encodeURIComponent('site:bedetheque.com ' + title);
    }
    function closeModal(id) {
        if (id === 'image-modal') {
            if (document.fullscreenElement && document.fullscreenElement.id === 'image-modal') {
                document.exitFullscreen().catch(() => {});
            }
            if (typeof _setPreviewFullscreenState === 'function') _setPreviewFullscreenState(false);
        }
        const el = document.getElementById(id);
        if (el) el.style.display = 'none';
    }
    document.addEventListener('keydown', e=>{ 
        if(e.key==='Escape') { 
            closeModal('settings-modal'); 
            closeModal('search-modal'); 
            closeModal('downloads-modal'); 
            closeModal('image-modal'); 
            return;
        }
        const imgModal = document.getElementById('image-modal');
        if (imgModal && imgModal.style.display === 'flex' && window._previewArchive) {
            if (e.key === 'ArrowLeft') {
                e.preventDefault();
                setPreviewArchivePage(window._previewArchive.page - 1);
            } else if (e.key === 'ArrowRight') {
                e.preventDefault();
                setPreviewArchivePage(window._previewArchive.page + 1);
            }
        }
    });

    let currentPreviewMsgId = null;

    function renderImageModalActions() {
        const actionsEl = document.getElementById('image-modal-actions');
        if (!actionsEl) return;
        const d = currentPreviewMsgId ? DATA.find(x => x.message_id === currentPreviewMsgId) : null;
        if (!d) {
            actionsEl.style.display = 'none';
            actionsEl.innerHTML = '';
            return;
        }
        actionsEl.style.display = 'flex';
        const isSel = selected.has(d.message_id);
        const isPinned = toReadList.has(d.filename);
        const inQueue = downloadQueue.some(q => q.message_id === d.message_id);
        const bdt = bdtUrl(d.filename);

        const selStyle = isSel
            ? 'background:#22c55e;color:#fff;border:1px solid #22c55e;'
            : (inQueue ? 'background:#064e3b;color:#10b981;border:1px solid #10b98180;' : 'background:#1e293b;color:#e2e8f0;border:1px solid #475569;');
        const selLabel = isSel ? '✓ Sélectionnée' : (inQueue ? '🛒 Dans le panier' : '✓ Télécharger');

        const pinStyle = isPinned
            ? 'background:#f59e0b;color:#fff;border:1px solid #fbbf24;'
            : 'background:#1e293b;color:#e2e8f0;border:1px solid #475569;';
        const pinLabel = isPinned ? '📌 Dans la pile' : '📌 Punaiser';

        actionsEl.innerHTML = `
            <button type="button" class="btn" style="${selStyle}padding:6px 12px;font-size:13px;" onclick="toggleCardSelection(${d.message_id}); renderImageModalActions();">${selLabel}</button>
            <button type="button" class="btn" style="${pinStyle}padding:6px 12px;font-size:13px;" onclick="addToRead(${d.message_id}, '${escAttr(d.status)}', DATA.find(x=>x.message_id===${d.message_id}).filename, ${d.channel}); renderImageModalActions();">${pinLabel}</button>
            <button type="button" class="btn" style="background:#450a0a;color:#fca5a5;border:1px solid #ef444480;padding:6px 12px;font-size:13px;" onclick="closeModal('image-modal'); excludeBD(${d.message_id}, DATA.find(x=>x.message_id===${d.message_id}).filename);">🚫 Exclure</button>
            ${bdt ? `<a class="btn" href="${bdt}" target="_blank" style="background:#1e293b;color:#60a5fa;border:1px solid #3b82f680;padding:6px 12px;font-size:13px;text-decoration:none;">📚 BDthèque</a>` : ''}
        `;
    }

    window._previewArchive = null;
    window._previewJustSwiped = false;
    window._previewFullscreen = false;

    function _setPreviewFullscreenState(isFs) {
        window._previewFullscreen = !!isFs;
        const modal = document.getElementById('image-modal');
        const img = document.getElementById('image-modal-img');
        const titleEl = document.getElementById('image-modal-title');
        const actionsEl = document.getElementById('image-modal-actions');
        if (modal) {
            modal.style.background = isFs ? '#000' : 'rgba(0, 0, 0, 0.88)';
            const wrap = modal.firstElementChild;
            if (wrap) {
                wrap.style.maxWidth = isFs ? '100vw' : '95vw';
                wrap.style.maxHeight = isFs ? '100vh' : '95vh';
            }
        }
        if (img) {
            img.style.maxWidth = isFs ? '100vw' : '90vw';
            img.style.maxHeight = isFs ? '96vh' : '76vh';
            img.style.borderRadius = isFs ? '0' : '8px';
            img.style.border = isFs ? 'none' : '1px solid #334155';
            img.style.cursor = isFs ? 'zoom-out' : 'zoom-in';
            img.title = isFs
                ? 'Cliquer sur l\'image pour quitter le plein écran (cliquer dehors pour fermer)'
                : 'Cliquer sur l\'image pour passer en plein écran (cliquer dehors pour fermer)';
        }
        if (titleEl) titleEl.style.display = isFs ? 'none' : 'block';
        if (actionsEl && isFs) actionsEl.style.display = 'none';
        else if (!isFs) renderImageModalActions();
    }

    function toggleImageModalFullscreen() {
        const modal = document.getElementById('image-modal');
        if (!modal) return;
        const goingFs = !window._previewFullscreen;
        _setPreviewFullscreenState(goingFs);
        if (goingFs) {
            if (modal.requestFullscreen && !document.fullscreenElement) {
                modal.requestFullscreen().catch(() => {});
            }
        } else {
            if (document.fullscreenElement && document.fullscreenElement.id === 'image-modal') {
                document.exitFullscreen().catch(() => {});
            }
        }
    }

    document.addEventListener('fullscreenchange', () => {
        const modal = document.getElementById('image-modal');
        if (!document.fullscreenElement && window._previewFullscreen && modal && modal.style.display === 'flex') {
            _setPreviewFullscreenState(false);
        }
    });

    function _updatePreviewArchiveControls() {
        const prevBtn = document.getElementById('image-modal-prev');
        const nextBtn = document.getElementById('image-modal-next');
        const pagerEl = document.getElementById('image-modal-pager');
        const arch = window._previewArchive;
        if (!arch || !arch.total || arch.total <= 1) {
            if (prevBtn) prevBtn.style.display = 'none';
            if (nextBtn) nextBtn.style.display = 'none';
            if (pagerEl) pagerEl.style.display = 'none';
            return;
        }
        if (prevBtn) {
            prevBtn.style.display = 'flex';
            prevBtn.disabled = arch.page <= 0;
            prevBtn.style.opacity = arch.page <= 0 ? '0.35' : '1';
        }
        if (nextBtn) {
            nextBtn.style.display = 'flex';
            nextBtn.disabled = arch.page >= arch.total - 1;
            nextBtn.style.opacity = arch.page >= arch.total - 1 ? '0.35' : '1';
        }
        if (pagerEl) {
            pagerEl.style.display = 'block';
            pagerEl.textContent = `Page ${arch.page + 1} / ${arch.total}  (← / → ou glisser)`;
        }
    }

    const _previewPreloaded = new Set();
    function _preloadPreviewPage(path, pageIdx, total) {
        if (!path || pageIdx < 0 || pageIdx >= total) return;
        const url = `/api/archive/page?path=${encodeURIComponent(path)}&page=${pageIdx}`;
        if (_previewPreloaded.has(url)) return;
        _previewPreloaded.add(url);
        const im = new Image();
        im.src = url;
    }

    function setPreviewArchivePage(pageIdx) {
        const arch = window._previewArchive;
        if (!arch || !arch.path || arch.total <= 0) return;
        const next = Math.max(0, Math.min(arch.total - 1, pageIdx));
        if (next === arch.page) return;
        arch.page = next;
        const img = document.getElementById('image-modal-img');
        if (img) img.src = `/api/archive/page?path=${encodeURIComponent(arch.path)}&page=${next}`;
        const titleEl = document.getElementById('image-modal-title');
        if (titleEl) titleEl.textContent = arch.baseTitle ? `${arch.baseTitle} — ${next + 1}/${arch.total}` : `${next + 1}/${arch.total}`;
        _updatePreviewArchiveControls();
        _preloadPreviewPage(arch.path, next + 1, arch.total);
        _preloadPreviewPage(arch.path, next - 1, arch.total);
        if (document.getElementById('organize-modal')?.style.display === 'flex' && currentOrganizeSource === arch.path) {
            setOrganizePage(next);
        }
    }

    async function openLocalArchivePreview(path, title, coverUrl) {
        if (!path || !coverUrl) return;
        const arch = { path, page: 0, total: 0, baseTitle: title || '' };
        openImagePreview(coverUrl, title || '', null, arch);
        try {
            const res = await fetch(`/api/archive/inspect?path=${encodeURIComponent(path)}`);
            if (!res.ok) return;
            const info = await res.json();
            const total = info.pages_count || 0;
            if (total > 1 && window._previewArchive && window._previewArchive.path === path && document.getElementById('image-modal')?.style.display === 'flex') {
                window._previewArchive.total = total;
                const titleEl = document.getElementById('image-modal-title');
                if (titleEl) titleEl.textContent = title ? `${title} — 1/${total}` : `1/${total}`;
                _updatePreviewArchiveControls();
                _preloadPreviewPage(path, 1, total);
            }
        } catch (e) {}
    }

    function openOrganizeImagePreview() {
        const imgEl = document.getElementById('org-cover-img');
        if (!imgEl || !imgEl.src) return;
        const baseTitle = document.getElementById('org-series')?.value.trim() || 'BD';
        const arch = (currentOrganizeSource && orgTotalPages > 1)
            ? { path: currentOrganizeSource, page: orgCurrentPage || 0, total: orgTotalPages, baseTitle }
            : null;
        const title = arch ? `${baseTitle} — ${arch.page + 1}/${arch.total}` : baseTitle;
        openImagePreview(imgEl.src, title, null, arch);
        if (arch) _preloadPreviewPage(arch.path, arch.page + 1, arch.total);
    }

    (function initImageModalSwipe() {
        const img = document.getElementById('image-modal-img');
        if (!img) return;
        let startX = 0, startY = 0;
        img.addEventListener('touchstart', (e) => {
            if (!e.touches || !e.touches.length) return;
            startX = e.touches[0].clientX;
            startY = e.touches[0].clientY;
        }, { passive: true });
        img.addEventListener('touchend', (e) => {
            if (!window._previewArchive || !e.changedTouches || !e.changedTouches.length) return;
            const dx = e.changedTouches[0].clientX - startX;
            const dy = e.changedTouches[0].clientY - startY;
            if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy) * 1.2) {
                window._previewJustSwiped = true;
                setTimeout(() => { window._previewJustSwiped = false; }, 250);
                setPreviewArchivePage(window._previewArchive.page + (dx < 0 ? 1 : -1));
            }
        }, { passive: true });
    })();

    function openImagePreview(src, title, msgId = null, archiveOpts = null) {
        if (!src) return;
        const modal = document.getElementById('image-modal');
        const img = document.getElementById('image-modal-img');
        const titleEl = document.getElementById('image-modal-title');
        currentPreviewMsgId = msgId;
        window._previewArchive = archiveOpts ? { ...archiveOpts } : null;
        img.src = src;
        titleEl.textContent = title || '';
        _updatePreviewArchiveControls();
        renderImageModalActions();
        modal.style.display = 'flex';
    }

    /* Scanner Dynamique */
    
    
    
    function addDownloadTask(msg_id, channel, filename, toRead) {
        if (!downloadQueue.find(q => q.message_id === msg_id)) {
            downloadQueue.push({
                message_id: msg_id,
                channel: channel,
                filename: filename,
                to_read: toRead
            });
        } else {
            const item = downloadQueue.find(q => q.message_id === msg_id);
            if (toRead) item.to_read = true;
        }
        updateQueueIndicator();
    }

    function addToRead(msg_id, status, filename, channel) {
        const btn = document.getElementById('btn-read-' + msg_id);
        const bRead = document.getElementById('badge-read-' + msg_id);
        
        if (toReadList.has(filename)) {
            if(btn) { btn.classList.remove('pinned'); btn.title = 'Ajouter à la pile à lire'; btn.style.transform = 'scale(0.8)'; setTimeout(()=>btn.style.transform='none',200); }
            if(bRead) { bRead.style.display = 'none'; }
            toReadList.delete(filename);
            fetch('/api/remove_to_read', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({filename: filename})
            });
            const qItem = downloadQueue.find(q => q.message_id === msg_id);
            if (qItem) {
                qItem.to_read = false;
            }
            return;
        }
        
        if (status === 'DOUBLON') {
            const item = DATA.find(d => d.message_id === msg_id);
            if (item && item.everything_results && item.everything_results.length > 0) {
                const localPath = item.everything_results[0].path;
                const localName = item.everything_results[0].filename;
                const fullLocalPath = localPath.endsWith("\\") ? localPath + localName : localPath + "\\" + localName;
                
                if(btn) { btn.classList.add('pinned'); btn.title = 'Retirer de la pile à lire'; btn.style.transform = 'scale(1.2)'; setTimeout(()=>btn.style.transform='none',200); }
                if(bRead) { 
                    bRead.className = 'badge'; 
                    bRead.style.cssText = 'background:#78350f; color:#fde68a; border:1px solid #f59e0b80; cursor:pointer;'; 
                    bRead.innerText = '📚 Pile à lire'; 
                    bRead.title = 'Retirer de la pile à lire'; 
                    bRead.style.display = 'inline-block'; 
                    bRead.onclick = (e) => { e.stopPropagation(); addToRead(msg_id, status, filename, channel); };
                }
                toReadList.add(filename);
                
                fetch('/api/add_to_read_local', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({
                        local_path: fullLocalPath,
                        message_id: msg_id,
                        filename: filename
                    })
                });
            }
        } else {
            if(btn) { btn.classList.add('pinned'); btn.title = 'Retirer de la pile à lire'; btn.style.transform = 'scale(1.2)'; setTimeout(()=>btn.style.transform='none',200); }
            if(bRead) { 
                bRead.className = 'badge'; 
                bRead.style.cssText = 'background:#78350f; color:#fde68a; border:1px solid #f59e0b80; cursor:pointer;'; 
                bRead.innerText = '📚 Pile à lire'; 
                bRead.title = 'Retirer de la pile à lire'; 
                bRead.style.display = 'inline-block'; 
                bRead.onclick = (e) => { e.stopPropagation(); addToRead(msg_id, status, filename, channel); };
            }
            toReadList.add(filename);
            
            const qItem = downloadQueue.find(q => q.message_id === msg_id);
            if (qItem) {
                qItem.to_read = true;
            } else if (!selected.has(msg_id)) {
                selected.add(msg_id);
                updateCounter(DATA.length);
                const card = document.querySelector(`.card[data-id="${msg_id}"]`);
                if (card) card.classList.add('selected');
            }
        }
    }

    let currentView = 'scrap'; // 'scan', 'pile', 'everything', 'duplicates', 'scrap'
    let viewHistory = ['scan'];
    
    function switchView(view) {
        if (currentView === view) return;
        viewHistory.push(currentView);
        currentView = view;
        applyViewParams();
    }
    
    function goBack() {
        if (viewHistory.length > 0) {
            currentView = viewHistory.pop();
            applyViewParams();
        } else {
            currentView = 'scan';
            applyViewParams();
        }
    }
    
    function applyViewParams() {
        document.getElementById('grid').style.display = 'none';
        document.getElementById('pile-grid').style.display = 'none';
        document.getElementById('everything-grid').style.display = 'none';
        document.getElementById('duplicates-view').style.display = 'none';
        document.getElementById('scrap-view').style.display = 'none';
        document.getElementById('scan-controls').style.display = 'none';
        document.getElementById('no-results').style.display = 'none';
        
        document.getElementById('btn-pile').innerHTML = '📚 <span class="hide-mobile">Pile à lire</span>';
        document.getElementById('btn-pile').style.background = "#f59e0b";
        document.getElementById('btn-local-dups').innerHTML = '⚖️ <span class="hide-mobile">Doublons</span>';
        document.getElementById('btn-local-dups').style.background = "#1e293b";
        document.getElementById('btn-scrap-queue').innerHTML = '🏷️ <span class="hide-mobile">À scrapper</span>';
        document.getElementById('btn-scrap-queue').style.background = "#1e293b";
        document.getElementById('btn-everything').innerHTML = "🔍";
        document.getElementById('btn-everything').style.background = "#3b82f6";
        document.getElementById('btn-everything').style.display = "inline-flex";
        document.getElementById('btn-everything-back').style.display = "none";
        
        if (currentView === 'scan') {
            document.getElementById('grid').style.display = 'grid';
            document.getElementById('scan-controls').style.display = 'flex';
        } else if (currentView === 'pile') {
            document.getElementById('pile-grid').style.display = 'grid';
            document.getElementById('btn-pile').innerHTML = "🔙 Retour";
            document.getElementById('btn-pile').style.background = "#64748b";
        } else if (currentView === 'everything') {
            document.getElementById('everything-grid').style.display = 'flex';
            document.getElementById('btn-everything').style.display = "none";
            document.getElementById('btn-everything-back').style.display = "inline-flex";
        } else if (currentView === 'duplicates') {
            document.getElementById('duplicates-view').style.display = 'flex';
            document.getElementById('btn-local-dups').innerHTML = "🔙 Retour";
            document.getElementById('btn-local-dups').style.background = "#64748b";
        } else if (currentView === 'scrap') {
            document.getElementById('scrap-view').style.display = 'flex';
            document.getElementById('btn-scrap-queue').innerHTML = "🔙 Retour";
            document.getElementById('btn-scrap-queue').style.background = "#64748b";
        }
    }
    
    function togglePileALire() {
        if (currentView === 'pile') {
            goBack();
        } else {
            switchView('pile');
            const pGrid = document.getElementById('pile-grid');
            pGrid.innerHTML = "<h2 style='grid-column: 1 / -1; color: white;'>Chargement de la pile à lire...</h2>";
            document.getElementById('no-results').style.display = 'none';
            fetch('/api/list_to_read').then(r=>r.json()).then(items => {
                if (!items || items.length === 0) { pGrid.innerHTML = "<h2 style='grid-column: 1 / -1; color: white;'>La pile à lire est vide.</h2>"; return; }
                pGrid.innerHTML = items.map(d => {
                    const cleanName = d.filename.replace(/_/g,' ').replace(/\.(cbz|cbr|pdf)$/i,'');
                    const safeClean = cleanName.replace(/'/g, "\\'").replace(/"/g, "&quot;");
                    const imgH = `<img class="cover" src="${d.thumb_url}" alt="" onerror="this.style.display='none';this.nextElementSibling.style.display='flex'" onclick="openImagePreview('${d.thumb_url}', '${safeClean}')"><div class="cover" style="display:none;align-items:center;justify-content:center;color:#475569;font-size:3rem;background:#0f172a">${d.filename[0].toUpperCase()}</div>`;
                    const extMatch = d.filename.match(/\.([a-z0-9]+)$/i);
                    const ext = extMatch ? extMatch[1].toUpperCase() : '';
                    return `<div class="card">${imgH}<div class="pin-link pinned" onclick="event.stopPropagation(); removeFromRead('${d.filename.replace(/'/g, "\\'")}')" title="Retirer de la pile à lire">📌</div><div class="card-info" style="margin-top:auto;"><div class="card-title">${cleanName} <span style="font-size:9px; background:#334155; padding:2px 4px; border-radius:4px; vertical-align:middle; color:#e2e8f0; font-weight:normal;">${ext}</span></div></div></div>`;
                }).join('');
            });
        }
    }
    
    function removeFromRead(filename) {
        toReadList.delete(filename);
        fetch('/api/remove_to_read', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({filename: filename})
        }).then(() => {
            // refresh pile
            currentView = 'scan';
            togglePileALire();
        });
    }

    let localViewMode = localStorage.getItem('localViewMode') || 'list';
    let lastLocalResults = [];

    function escAttr(s) {
        return String(s || '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    function setLocalViewMode(mode) {
        localViewMode = mode;
        localStorage.setItem('localViewMode', mode);
        renderLocalResults();
    }

    function buildLocalClassifyBtn(fullPath, filename, extraStyle = '') {
        const libRoot = (document.getElementById('library_root')?.value || appConfig.library_root || 'F:\\BD')
            .replace(/[\\/]+$/, '').toLowerCase();
        const classifiedRoots = [libRoot, 'f:\\bd topectra'];
        const fpLow = (fullPath || '').toLowerCase();
        const isClassified = classifiedRoots.some(r => fpLow.startsWith(r + '\\') || fpLow.startsWith(r + '/'));
        if (isClassified) {
            return `<button type="button" class="btn" style="padding:4px 8px; font-size:11px; background:#052e16; color:#4ade80; border:1px solid #22c55e60; ${extraStyle}" data-path="${escAttr(fullPath)}" data-name="${escAttr(filename)}" onclick="openOrganizeModal(this.dataset.path, this.dataset.name)" title="Déjà classée dans la bibliothèque (cliquer pour modifier/re-scrapper)">✅ Classée</button>`;
        }
        return `<button type="button" class="btn" style="padding:4px 8px; font-size:11px; background:#0284c7; color:white; border:none; ${extraStyle}" data-path="${escAttr(fullPath)}" data-name="${escAttr(filename)}" onclick="openOrganizeModal(this.dataset.path, this.dataset.name)" title="Scrapper les métadonnées, renommer et déplacer vers F:\\BD">🏷️ Classer</button>`;
    }

    function renderLocalResults() {
        const eGrid = document.getElementById('everything-grid');
        if (!lastLocalResults || lastLocalResults.length === 0) {
            eGrid.innerHTML = "<h2 style='color: white;'>Aucun résultat local trouvé.</h2>";
            return;
        }

        const isGrid = localViewMode === 'grid';
        const btnStyle = (active) => active
            ? 'background:#3b82f6;color:white;border:1px solid #60a5fa;'
            : 'background:#1e293b;color:#94a3b8;border:1px solid #334155;';

        const headerHtml = `
            <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px; margin-bottom:10px;">
                <h2 style="color: white; font-size: 1.1rem; margin: 0;">Résultats Everything (${lastLocalResults.length}) :</h2>
                <div style="display:flex; gap:6px;">
                    <button type="button" class="btn" onclick="setLocalViewMode('list')" style="padding:5px 10px; font-size:12px; ${btnStyle(!isGrid)}">☰ Liste</button>
                    <button type="button" class="btn" onclick="setLocalViewMode('grid')" style="padding:5px 10px; font-size:12px; ${btnStyle(isGrid)}">⊞ Grille</button>
                </div>
            </div>`;

        if (isGrid) {
            const cardsHtml = lastLocalResults.map(r => {
                const extMatch = r.filename.match(/\.([a-z0-9]+)$/i);
                const ext = extMatch ? extMatch[1].toUpperCase() : '';
                const cleanName = r.filename.replace(/_/g, ' ').replace(/\.(cbz|cbr|pdf|epub|rar|zip)$/i, '');
                const sep = r.path && !r.path.endsWith('\\') && !r.path.endsWith('/') ? '\\' : '';
                const fullPath = r.path + sep + r.filename;
                const coverUrl = `/api/local_cover?path=${encodeURIComponent(fullPath)}`;
                const thumbUrl = `${coverUrl}&thumb=1`;
                const canExtract = ['CBZ', 'ZIP', 'CBR', 'RAR'].includes(ext);
                const sizeStr = (r.size / 1024 / 1024).toFixed(1) + ' Mo';

                const placeholder = `<div class="cover" style="display:flex;flex-direction:column;align-items:center;justify-content:center;color:#64748b;background:#0f172a;cursor:default;"><span style="font-size:2.4rem;opacity:0.6;">📚</span><span style="font-size:11px;margin-top:6px;color:#94a3b8;font-weight:600;">${ext || 'LOCAL'}</span></div>`;
                const imgHtml = canExtract
                    ? `<img class="cover" src="${thumbUrl}" loading="lazy" alt="" data-path="${escAttr(fullPath)}" data-src="${escAttr(coverUrl)}" data-title="${escAttr(cleanName)}" onclick="openLocalArchivePreview(this.dataset.path, this.dataset.title, this.dataset.src)" onerror="this.style.display='none';this.nextElementSibling.style.display='flex'"><div class="cover" style="display:none;flex-direction:column;align-items:center;justify-content:center;color:#64748b;background:#0f172a;cursor:default;"><span style="font-size:2.4rem;opacity:0.6;">📚</span><span style="font-size:11px;margin-top:6px;color:#94a3b8;font-weight:600;">${ext}</span></div>`
                    : placeholder;

                return `<div class="card" style="cursor:default;">
                    ${imgHtml}
                    <div class="card-info">
                        <div class="card-title" data-fn="${escAttr(fullPath)}" onmouseenter="showTip(this.dataset.fn)" onmouseleave="hideTip()" style="display:flex; align-items:center;">
                            <span style="font-size:9px; background:#334155; padding:2px 4px; border-radius:4px; vertical-align:middle; color:#e2e8f0; font-weight:normal; margin-right:4px;">${ext}</span>${escAttr(cleanName)}
                        </div>
                        <div class="card-meta">${sizeStr}</div>
                        <div class="card-meta" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${escAttr(r.path)}">${escAttr(r.path)}</div>
                        ${buildLocalClassifyBtn(fullPath, r.filename, 'margin-top:4px; padding:3px 6px; font-size:10px; align-self:flex-start;')}
                    </div>
                </div>`;
            }).join('');

            eGrid.innerHTML = headerHtml + `<div class="grid" style="padding:0;">${cardsHtml}</div>`;
            return;
        }

        const rowsHtml = lastLocalResults.map(r => {
            const extMatch = r.filename.match(/\.([a-z0-9]+)$/i);
            const ext = extMatch ? extMatch[1].toUpperCase() : '';
            const cleanName = r.filename.replace(/_/g, ' ').replace(/\.(cbz|cbr|pdf|epub|rar|zip)$/i, '');
            const titleHtml = `<span style="font-size:9px; background:#334155; padding:2px 4px; border-radius:4px; vertical-align:middle; color:#e2e8f0; font-weight:normal; margin-right:4px;">${ext}</span>${escAttr(cleanName)}`;
            const sizeStr = (r.size / 1024 / 1024).toFixed(1) + ' Mo';
            const sep = r.path && !r.path.endsWith('\\') && !r.path.endsWith('/') ? '\\' : '';
            const fullPath = r.path + sep + r.filename;
            const coverUrl = `/api/local_cover?path=${encodeURIComponent(fullPath)}`;
            const thumbUrl = `${coverUrl}&thumb=1`;
            const canExtract = ['CBZ', 'ZIP', 'CBR', 'RAR'].includes(ext);

            const thumbFallback = `<div style="width:42px; height:56px; border-radius:4px; background:#0f172a; border:1px solid #334155; display:flex; align-items:center; justify-content:center; color:#64748b; font-size:18px; flex-shrink:0;">📚</div>`;
            const thumbHtml = canExtract
                ? `<img src="${thumbUrl}" loading="lazy" alt="" data-path="${escAttr(fullPath)}" data-src="${escAttr(coverUrl)}" data-title="${escAttr(cleanName)}" onclick="openLocalArchivePreview(this.dataset.path, this.dataset.title, this.dataset.src)" onerror="this.style.display='none';this.nextElementSibling.style.display='flex'" style="width:42px; height:56px; object-fit:cover; object-position:left center; border-radius:4px; background:#0f172a; cursor:zoom-in; flex-shrink:0;"><div style="display:none; width:42px; height:56px; border-radius:4px; background:#0f172a; border:1px solid #334155; align-items:center; justify-content:center; color:#64748b; font-size:18px; flex-shrink:0;">📚</div>`
                : thumbFallback;

            return `<div style="display:flex; align-items:center; background:#1e293b; padding:10px 15px; border-radius:6px; border-left: 4px solid #3b82f6; gap: 15px;">
              ${thumbHtml}
              <div style="flex:1; min-width:0;">
                  <div style="font-weight:bold; color:white; font-size:14px; display:flex; align-items:center;">${titleHtml}</div>
                  <div style="color:#94a3b8; font-size:11px; margin-top:2px; word-break: break-all;">${escAttr(r.path)}</div>
              </div>
              <div style="color:#94a3b8; font-size:12px; min-width: 60px; text-align:right;">${sizeStr}</div>
              ${buildLocalClassifyBtn(fullPath, r.filename)}
            </div>`;
        }).join('');

        eGrid.innerHTML = headerHtml + rowsHtml;
    }

    async function executeLocalSearch() {
        const query = document.getElementById('local-search').value.trim();
        if(!query) return;
        
        switchView('everything');
        const eGrid = document.getElementById('everything-grid');
        eGrid.innerHTML = "<h2 style='color: white;'>Recherche locale en cours...</h2>";
        
        try {
            const res = await fetch(`/api/everything?q=${encodeURIComponent(query)}&original=`);
            lastLocalResults = await res.json();
            renderLocalResults();
        } catch(e) {
            eGrid.innerHTML = "<h2 style='color: #ef4444;'>Erreur lors de la recherche Everything.</h2>";
        }
    }

    let lastChronoState = null;

    async function startTgSearch() {
        const q = document.getElementById('tg-search').value.trim();
        if(!q) return;
        if (!currentSearchQuery && DATA.length > 0) {
            lastChronoState = {
                data: [...DATA],
                lastScanDate: lastScanDate,
                hasMoreResults: hasMoreResults,
                statusText: statusDiv.innerText
            };
        }
        if (selected.size > 0) {
            addToQueueFromSelection();
        }
        currentSearchQuery = q;
        searchSkipCount = 0;
        startDynamicScan(false, q);
    }

    async function goPreviousPage() {
        if (scanHistory.length < 2) return;
        if (selected.size > 0) {
            addToQueueFromSelection();
        }
        scanHistory.pop(); // Remove current page state
        const prev = scanHistory.pop(); // Get previous page state
        startDynamicScan(false, null, prev);
    }

    function stopScan() {
        isScanning = false;
        autoScrollPaused = true;
        if (currentWebSocket) {
            currentWebSocket.close();
            currentWebSocket = null;
        }
        statusDiv.innerText = "Scan arrêté manuellement.";
        statusDiv.style.color = "#f59e0b";
        setNavigationDisabled(false);
        document.getElementById('btn-scan-stop').style.display = 'none';
        document.getElementById('btn-search-stop').style.display = 'none';
        
        if (lastScanDate && currentView === 'scan') {
             hasMoreResults = true;
             document.getElementById('btn-scan-next').style.display = 'inline-block';
             updateNextPageSentinel();
        }
    }

    async function startDynamicScan(continueFromLast = false, searchQuery = null, restoreState = null) {
        if (isScanning) return;
        if (selected.size > 0 && (!continueFromLast || restoreState)) {
            addToQueueFromSelection();
        }
        isScanning = true;
        autoScrollPaused = false;
        hasMoreResults = false;
        currentView = 'scan';
        viewHistory = [];
        applyViewParams();
        
        if (restoreState) {
            currentSearchQuery = restoreState.query;
            searchSkipCount = restoreState.skip;
            lastScanDate = restoreState.date;
            if (currentSearchQuery) {
                document.getElementById('tg-search').value = currentSearchQuery;
            }
            continueFromLast = restoreState.isContinue;
            searchQuery = currentSearchQuery;
        } else if (!continueFromLast) {
            scanHistory = [];
        }
        
        if (!restoreState) {
            scanHistory.push({
                query: searchQuery,
                skip: continueFromLast && searchQuery ? searchSkipCount : 0,
                date: continueFromLast && !searchQuery ? lastScanDate : null,
                isContinue: continueFromLast
            });
        } else {
            scanHistory.push(restoreState);
        }
        
        const isAppendMode = continueFromLast && !restoreState;
        if (!isAppendMode) {
            grid.innerHTML = "";
            DATA.length = 0;
            selected.clear();
        } else {
            const oldNext = document.getElementById('infinite-scroll-sentinel');
            if (oldNext) oldNext.remove();
        }
        
        const showPrev = scanHistory.length > 1;
        document.getElementById('btn-scan-prev').style.display = showPrev && !searchQuery ? 'inline-block' : 'none';
        document.getElementById('btn-search-prev').style.display = showPrev && searchQuery ? 'inline-block' : 'none';
        document.getElementById('btn-scan-next').style.display = 'none'; 
        document.getElementById('btn-search-next').style.display = 'none';
        
        if (continueFromLast && lastScanDate && !searchQuery) {
            const titleDate = document.getElementById('title-scan-date');
            let dateOnly = lastScanDate;
            if (lastScanDate.includes('T')) {
                dateOnly = lastScanDate.split('T')[0];
            } else if (lastScanDate.includes(' ')) {
                dateOnly = lastScanDate.split(' ')[0];
            }
            if (titleDate) {
                titleDate.innerText = '[' + formatFr(dateOnly) + ']';
            }
        }
        
        updateCounter();
        
        setNavigationDisabled(true);
        statusDiv.innerText = "Connexion...";
        
        let wsUrl = `ws://${window.location.host}/api/scan_stream`;
        const params = [];
        if (activeChannelId) {
            params.push(`channel_id=${activeChannelId}`);
        }
        if (searchQuery) {
            params.push(`search_query=${encodeURIComponent(searchQuery)}`);
            if (continueFromLast) {
                params.push(`skip=${searchSkipCount}`);
            }
        } else {
            currentSearchQuery = null;
            if (continueFromLast && lastScanDate) {
                params.push(`continue_date=${encodeURIComponent(lastScanDate)}`);
                let dateOnly = lastScanDate;
                if (dateOnly.includes('T')) dateOnly = dateOnly.split('T')[0];
                else if (dateOnly.includes(' ')) dateOnly = dateOnly.split(' ')[0];
                updateDateDisplay(dateOnly);
            }
        }
        if (params.length > 0) wsUrl += "?" + params.join('&');
        
        if (currentWebSocket) currentWebSocket.close();
        currentWebSocket = new WebSocket(wsUrl);
        const ws = currentWebSocket;
        
        document.getElementById('btn-scan-stop').style.display = !searchQuery ? 'inline-block' : 'none';
        document.getElementById('btn-search-stop').style.display = searchQuery ? 'inline-block' : 'none';
        
        lastScanExcludedCount = 0;
        lastScanExclusionsTriggered = {};
        
        ws.onmessage = function(event) {
            const msg = JSON.parse(event.data);
            if (msg.type === "info") {
                statusDiv.innerText = msg.message;
            } else if (msg.type === "done") {
                isScanning = false;
                const parts = msg.message.split('parmi ');
                statusDiv.innerText = parts.length > 1 ? "Terminé ! " + parts[1] : msg.message;
                statusDiv.style.color = "#4ade80";
                setNavigationDisabled(false);
                document.getElementById('btn-scan-stop').style.display = 'none';
                document.getElementById('btn-search-stop').style.display = 'none';
                
                if (msg.total_excluded !== undefined) {
                    lastScanExcludedCount = msg.total_excluded;
                    lastScanExclusionsTriggered = msg.active_exclusions_triggered || {};
                    if (msg.filter_exclusions_enabled !== undefined) {
                        exclusionsFilterEnabled = msg.filter_exclusions_enabled;
                    }
                    updateExclusionsCount();
                }
                
                if (msg.last_date) {
                    lastScanDate = msg.last_date;
                    if (!searchQuery && activeChannelId) {
                        if (!appConfig.channel_start_dates) appConfig.channel_start_dates = {};
                        appConfig.channel_start_dates[activeChannelId.toString()] = msg.last_date;
                        const ch = channelsList.find(c => c.id === activeChannelId);
                        if (ch) ch.start_date = msg.last_date;
                        updateDateDisplay(msg.last_date);
                        renderSettingsChannelsList();
                    }
                }
                
                const foundCount = (msg.total_found !== undefined) ? msg.total_found : DATA.length;
                if (currentSearchQuery && foundCount > 0) {
                    hasMoreResults = true;
                    document.getElementById('btn-search-next').style.display = 'inline-block';
                } else if (msg.last_date && foundCount > 0) {
                    hasMoreResults = true;
                    document.getElementById('btn-scan-next').style.display = 'inline-block';
                } else {
                    hasMoreResults = false;
                }
                
                updateNextPageSentinel();
                updateFilterCounts();
                updateCounter();
                ws.close();
            } else if (msg.type === "error") {
                isScanning = false;
                statusDiv.innerText = "❌ ERREUR: " + msg.message;
                setNavigationDisabled(false);
            } else if (msg.type === "comic") {
                if (!DATA.some(x => x.message_id === msg.message_id)) {
                    DATA.push(msg);
                    if (currentSearchQuery) searchSkipCount++;
                    appendSingleComicToGrid(msg);
                }
            }
        };

        ws.onerror = function(e) {
            isScanning = false;
            statusDiv.innerText = "❌ Erreur WebSocket.";
            setNavigationDisabled(false);
        };
    }

    /* Rendu et filtres */
    let activeFilters = new Set(['NOUVEAU', 'INCERTAIN']);
    
    function applyFilters() {
      const q = document.getElementById('search').value.toLowerCase();
      const filtered = DATA.filter(d => {
        if (!activeFilters.has('ALL') && !activeFilters.has(d.status)) return false;
        if (q && !d.filename.toLowerCase().includes(q)) return false;
        return true;
      });
      renderGrid(filtered);
    }


    /* Fonctions de gestion avancée des exclusions */
    let lastScanExcludedCount = 0;
    let lastScanExclusionsTriggered = {};
    let cachedExclusions = [];
    let exclusionsFilterEnabled = true;
    let exclusionsSortMode = 'AZ';
    let exclusionsSearchQuery = '';

    function normalizeForMatching(text) {
        if (!text) return "";
        return text
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "") // Enlever les accents
            .toLowerCase()
            .replace(/[\-_.\s[\](){}+]+/g, " ")
            .trim();
    }

    function matchesExclusion(keyword, filename) {
        const k = normalizeForMatching(keyword);
        if (!k) return false;
        return normalizeForMatching(filename).includes(k);
    }

    function updateExclusionsCount() {
        fetch('/api/config').then(r=>r.json()).then(c => {
            cachedExclusions = c.exclude_keywords || [];
            exclusionsFilterEnabled = c.filter_exclusions_enabled !== false;
            
            const cnt = document.getElementById('header-exclusions-count');
            if(cnt) cnt.innerText = cachedExclusions.length;

            const pill = document.getElementById('header-exclusions-status-pill');
            if(pill) {
                if(exclusionsFilterEnabled) {
                    pill.innerText = "Actif";
                    pill.style.background = "#22c55e20";
                    pill.style.color = "#4ade80";
                    pill.style.borderColor = "#22c55e40";
                } else {
                    pill.innerText = "Désactivé";
                    pill.style.background = "#ef444420";
                    pill.style.color = "#f87171";
                    pill.style.borderColor = "#ef444440";
                }
            }

            const scanBadge = document.getElementById('header-scan-excluded-badge');
            if(scanBadge) {
                if(lastScanExcludedCount > 0) {
                    scanBadge.style.display = 'inline-block';
                    scanBadge.innerText = `${lastScanExcludedCount} masquée${lastScanExcludedCount > 1 ? 's' : ''}`;
                } else {
                    scanBadge.style.display = 'none';
                }
            }
        }).catch(()=>{});
    }

    function openExclusionsModal() {
        document.getElementById('exclusions-modal').style.display = 'flex';
        renderExclusionsModal();
    }

    function renderExclusionsModal() {
        fetch('/api/config').then(r=>r.json()).then(c => {
            cachedExclusions = c.exclude_keywords || [];
            exclusionsFilterEnabled = c.filter_exclusions_enabled !== false;
            
            const toggle = document.getElementById('toggle-filter-exclusions');
            if(toggle) toggle.checked = exclusionsFilterEnabled;

            const statusTitle = document.getElementById('filter-status-title');
            const statusSubtitle = document.getElementById('filter-status-subtitle');
            if(statusTitle && statusSubtitle) {
                if(exclusionsFilterEnabled) {
                    statusTitle.innerText = "Filtrage des exclusions actif";
                    statusTitle.style.color = "#4ade80";
                    statusSubtitle.innerText = "Les BD de ces séries sont ignorées et masquées lors des scans Telegram";
                } else {
                    statusTitle.innerText = "Filtrage des exclusions DÉSACTIVÉ";
                    statusTitle.style.color = "#f87171";
                    statusSubtitle.innerText = "Toutes les BD apparaîtront lors des scans (aucune série n'est masquée)";
                }
            }

            // Affichage des statistiques du dernier scan
            const scanPill = document.getElementById('scan-exclusions-pill');
            const scanPillCount = document.getElementById('scan-exclusions-pill-count');
            const scanTrigContainer = document.getElementById('scan-triggered-container');
            const scanTrigList = document.getElementById('scan-triggered-list');
            const scanTrigTotal = document.getElementById('scan-triggered-total');

            if(lastScanExcludedCount > 0) {
                if(scanPill) { scanPill.style.display = 'block'; scanPillCount.innerText = lastScanExcludedCount; }
                if(scanTrigContainer && scanTrigList) {
                    scanTrigContainer.style.display = 'block';
                    scanTrigTotal.innerText = `${lastScanExcludedCount} BD au total`;
                    const triggeredKeys = Object.keys(lastScanExclusionsTriggered);
                    if(triggeredKeys.length > 0) {
                        scanTrigList.innerHTML = triggeredKeys.map(k => {
                            const count = lastScanExclusionsTriggered[k];
                            return `<div style="background:#27272a; border:1px solid #ef444450; padding:3px 10px; border-radius:14px; font-size:12px; color:#fca5a5; display:inline-flex; align-items:center; gap:6px;">
                                <span>${k}</span>
                                <span style="background:#ef4444; color:white; border-radius:10px; padding:1px 6px; font-size:10px; font-weight:700;">${count}</span>
                            </div>`;
                        }).join('');
                    } else {
                        scanTrigList.innerHTML = `<span style="font-size:12px; color:#a1a1aa;">${lastScanExcludedCount} BD ont été filtrées lors du dernier scan.</span>`;
                    }
                }
            } else {
                if(scanPill) scanPill.style.display = 'none';
                if(scanTrigContainer) scanTrigContainer.style.display = 'none';
            }

            // Tri et filtrage de la liste
            let displayList = [...cachedExclusions];
            if(exclusionsSearchQuery) {
                const q = normalizeForMatching(exclusionsSearchQuery);
                displayList = displayList.filter(k => normalizeForMatching(k).includes(q));
            }
            if(exclusionsSortMode === 'AZ') {
                displayList.sort((a,b) => a.localeCompare(b, 'fr', {sensitivity: 'base'}));
            }

            const shownCountEl = document.getElementById('exclusions-shown-count');
            if(shownCountEl) shownCountEl.innerText = displayList.length;
            const totalBadge = document.getElementById('exclusions-total-badge');
            if(totalBadge) totalBadge.innerText = `${cachedExclusions.length} au total`;

            const listEl = document.getElementById('exclusions-list');
            if(!listEl) return;
            if(cachedExclusions.length === 0) {
                listEl.innerHTML = '<div class="help-text" style="padding:15px; text-align:center; width:100%;">Aucune série exclue. Ajoutez-en avec le champ ci-dessus ou en cliquant sur 🚫 sur une BD.</div>';
                return;
            }
            if(displayList.length === 0) {
                listEl.innerHTML = '<div class="help-text" style="padding:15px; text-align:center; width:100%;">Aucune exclusion ne correspond à votre recherche.</div>';
                return;
            }

            listEl.innerHTML = displayList.map(kw => {
                const safeKw = kw.replace(/'/g, "\\'").replace(/"/g, "&quot;");
                const isTriggered = lastScanExclusionsTriggered && lastScanExclusionsTriggered[kw];
                const trigBadge = isTriggered ? `<span style="background:#ef4444; color:white; border-radius:10px; padding:0 5px; font-size:10px; font-weight:bold; margin-left:4px;" title="${isTriggered} BD filtrées lors du scan">${isTriggered}</span>` : '';
                return `<div style="display:inline-flex; align-items:center; gap:6px; background:#1e293b; border:1px solid ${isTriggered ? '#ef4444' : '#ef444460'}; padding:5px 10px; border-radius:16px; font-size:12px; color:#f1f5f9; transition:all 0.15s;">
                    <span>${kw}</span>
                    ${trigBadge}
                    <button onclick="removeExclusionKeyword('${safeKw}')" style="background:#ef4444; color:white; border:none; border-radius:50%; width:18px; height:18px; display:inline-flex; align-items:center; justify-content:center; cursor:pointer; font-size:11px; padding:0; margin-left:2px;" title="Supprimer de la liste">✕</button>
                </div>`;
            }).join('');
        });
    }

    function toggleExclusionFiltering(enabled) {
        exclusionsFilterEnabled = enabled;
        fetch('/api/config', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({filter_exclusions_enabled: enabled})
        }).then(() => {
            updateExclusionsCount();
            renderExclusionsModal();
        });
    }

    function onSearchExclusionsInput(val) {
        exclusionsSearchQuery = val.trim();
        renderExclusionsModal();
    }

    function toggleExclusionsSort(mode) {
        exclusionsSortMode = mode;
        const btnAz = document.getElementById('btn-sort-exclusions-az');
        const btnRaw = document.getElementById('btn-sort-exclusions-raw');
        if(btnAz && btnRaw) {
            if(mode === 'AZ') {
                btnAz.style.background = '#3b82f6';
                btnAz.style.color = '#ffffff';
                btnRaw.style.background = '#1e293b';
                btnRaw.style.color = '#cbd5e1';
            } else {
                btnRaw.style.background = '#3b82f6';
                btnRaw.style.color = '#ffffff';
                btnAz.style.background = '#1e293b';
                btnAz.style.color = '#cbd5e1';
            }
        }
        renderExclusionsModal();
    }

    function cleanExclusionDuplicates() {
        if(!confirm("Nettoyer les variantes redondantes ? (Exemple : si 'Fluide Glacial' existe, la variante 'Fluide_Glacial' sera fusionnée)")) return;
        fetch('/api/config').then(r=>r.json()).then(c => {
            const arr = c.exclude_keywords || [];
            const seen = new Map();
            arr.forEach(kw => {
                const norm = normalizeForMatching(kw);
                if(!seen.has(norm)) {
                    // Préférer la forme avec espaces
                    seen.set(norm, kw.includes('_') ? kw.replace(/_/g, ' ') : kw);
                }
            });
            const cleaned = Array.from(seen.values());
            const removedCount = arr.length - cleaned.length;
            return fetch('/api/config', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({exclude_keywords: cleaned})
            }).then(() => {
                showToast(`Nettoyage terminé ! ${removedCount} variante(s) redondante(s) fusionnée(s).`, 'success');
                renderExclusionsModal();
                updateExclusionsCount();
            });
        });
    }

    function addExclusionKeyword() {
        const inp = document.getElementById('new-exclusion-input');
        if(!inp) return;
        const val = inp.value.trim();
        if(!val) return;
        fetch('/api/config').then(r=>r.json()).then(c => {
            const arr = c.exclude_keywords || [];
            const normVal = normalizeForMatching(val);
            if(!arr.some(k => normalizeForMatching(k) === normVal)) {
                arr.push(val);
                return fetch('/api/config', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({exclude_keywords: arr})
                });
            }
        }).then(() => {
            inp.value = '';
            renderExclusionsModal();
            updateExclusionsCount();
            filterGridByExclusions(val);
        });
    }

    function removeExclusionKeyword(keyword) {
        fetch('/api/config').then(r=>r.json()).then(c => {
            let arr = c.exclude_keywords || [];
            const normTarget = normalizeForMatching(keyword);
            arr = arr.filter(k => normalizeForMatching(k) !== normTarget);
            return fetch('/api/config', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({exclude_keywords: arr})
            });
        }).then(() => {
            renderExclusionsModal();
            updateExclusionsCount();
        });
    }
    
    function filterGridByExclusions(keyword) {
        if (!keyword) return;
        for (let i = DATA.length - 1; i >= 0; i--) {
            if (matchesExclusion(keyword, DATA[i].filename)) {
                DATA.splice(i, 1);
            }
        }
        applyFilters();
    }

    function excludeBD(msg_id, original_name) {
        let defaultVal = original_name.replace(/\.[^/.]+$/, "");
        // Remplacer les underscores par des espaces pour une exclusion plus propre
        defaultVal = defaultVal.replace(/_/g, ' ');
        // Nettoyer les tags courants (@canal, années entre parenthèses, crochets)
        defaultVal = defaultVal.replace(/@\S+/g, '').replace(/\(\d{4}\)/g, '').replace(/\[.*?\]/g, '').trim();
        // Extraire si possible la série (avant le premier tiret ou numéro)
        const parts = defaultVal.split(/\s+-\s+|\s+T\d+|\s+\d{2,}/i);
        if (parts.length > 0 && parts[0].trim().length >= 3) {
            defaultVal = parts[0].trim();
        }

        const input = document.getElementById('exclude-modal-input');
        if (input) input.value = defaultVal;
        document.getElementById('exclude-confirm-modal').style.display = 'flex';
        setTimeout(() => { if (input) { input.focus(); input.select(); } }, 50);
    }

    function confirmExcludeFromModal() {
        const input = document.getElementById('exclude-modal-input');
        if (!input) return;
        const term = input.value.trim();
        if (!term) return;

        closeModal('exclude-confirm-modal');

        fetch('/api/config').then(r=>r.json()).then(c => {
            const arr = c.exclude_keywords || [];
            const normTerm = normalizeForMatching(term);
            if(!arr.some(k => normalizeForMatching(k) === normTerm)) {
                arr.push(term);
                return fetch('/api/config', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({exclude_keywords: arr})
                });
            }
        }).then(() => {
            filterGridByExclusions(term);
            updateExclusionsCount();
            showToast(`🚫 '<b>${term}</b>' a été ajouté aux exclusions. Les BD correspondantes sont retirées.`, 'danger');
        }).catch(err => {
            showToast(`Erreur lors de l'enregistrement de l'exclusion.`, 'error');
        });
    }

    function toggleFilter(f) {
        if (f === 'ALL') {
            activeFilters.clear();
            activeFilters.add('ALL');
        } else {
            activeFilters.delete('ALL');
            if (activeFilters.has(f)) {
                activeFilters.delete(f);
                if (activeFilters.size === 0) activeFilters.add('ALL');
            } else {
                activeFilters.add(f);
            }
        }
        
        document.querySelectorAll('.fb').forEach(b => {
            if (activeFilters.has(b.dataset.f)) b.classList.add('active');
            else b.classList.remove('active');
        });
        applyFilters();
    }
    
    function updateFilterCounts() {
        const counts = {'ALL': DATA.length, 'NOUVEAU': 0, 'INCERTAIN': 0, 'DOUBLON': 0};
        DATA.forEach(d => { if(counts[d.status] !== undefined) counts[d.status]++; });
        document.getElementById('cnt-ALL').innerText = `(${counts['ALL']})`;
        document.getElementById('cnt-NOUVEAU').innerText = `(${counts['NOUVEAU']})`;
        document.getElementById('cnt-INCERTAIN').innerText = `(${counts['INCERTAIN']})`;
        document.getElementById('cnt-DOUBLON').innerText = `(${counts['DOUBLON']})`;
    }

    function matchesCurrentFilter(d) {
      const q = document.getElementById('search').value.toLowerCase();
      if (!activeFilters.has('ALL') && !activeFilters.has(d.status)) return false;
      if (q && !d.filename.toLowerCase().includes(q)) return false;
      return true;
    }

    function buildCardHtml(d) {
      const isSel = selected.has(d.message_id);
      const displayName = d.filename.replace(/_/g,' ').replace(/\.(cbz|cbr|pdf)$/i,'');
      const cleanName = displayName;
      const safeOriginal = d.filename.replace(/'/g, "\\'").replace(/"/g, "&quot;");
      const safeClean = cleanName.replace(/'/g, "\\'").replace(/"/g, "&quot;");
      const safeResults = encodeURIComponent(JSON.stringify(d.everything_results||[])).replace(/'/g, "%27");
      const color = COLORS[d.filename.charCodeAt(0) % COLORS.length];
      const isPinned = toReadList.has(d.filename);
      const inQueue = downloadQueue.some(q => q.message_id === d.message_id);
      
      const extMatch = d.filename.match(/\.([a-z0-9]+)$/i);
      const ext = extMatch ? extMatch[1].toUpperCase() : '';
      const titleHtml = `<span style="font-size:9px; background:#334155; padding:2px 4px; border-radius:4px; vertical-align:middle; color:#e2e8f0; font-weight:normal; margin-right:4px;">${ext}</span>${cleanName}`;
      
      let imgH;
      if (d.status === 'DOUBLON' || d.is_excluded) {
        if (d.thumb_url && !d.thumb_url.startsWith('/api/wait_thumb')) {
          imgH = `<img class="cover lazy-cover" data-src="${d.thumb_url}" alt="" onload="this.classList.add('loaded')" onerror="this.style.display='none';this.nextElementSibling.style.display='flex'"><div class="cover" style="display:none;align-items:center;justify-content:center;color:#64748b;font-size:2.2rem;background:linear-gradient(135deg,${color}33,#0f172a)"><span style="opacity:0.5;">📚</span></div>`;
        } else {
          imgH = `<div class="cover" style="display:flex;flex-direction:column;align-items:center;justify-content:center;color:#64748b;background:linear-gradient(135deg,${color}22,#0f172a);"><span style="font-size:2.2rem;opacity:0.6;">${d.is_excluded ? '🚫' : '📚'}</span><span style="font-size:11px;margin-top:6px;color:#94a3b8;font-weight:600;">${d.is_excluded ? 'Série Exclue' : 'Doublon Local'}</span></div>`;
        }
      } else if (d.thumb_url) {
        imgH = `<img class="cover lazy-cover" data-src="${d.thumb_url}" alt="" onload="this.classList.add('loaded')" onerror="this.style.display='none';this.nextElementSibling.style.display='flex'"><div class="cover" style="display:none;align-items:center;justify-content:center;color:#475569;font-size:3rem;background:linear-gradient(135deg,${color}44,#0f172a)">${d.filename[0].toUpperCase()}</div>`;
      } else {
        imgH = `<div class="cover" style="display:flex;align-items:center;justify-content:center;color:#475569;font-size:3rem;background:linear-gradient(135deg,${color}44,#0f172a)">${d.filename[0].toUpperCase()}</div>`;
      }
        
      const bdtH = (u => u ? `<a class="bdt-link" href="${u}" target="_blank" onclick="event.stopPropagation()" title="BDthèque">📚</a>` : '')(bdtUrl(d.filename));
      
      return `<div class="card${isSel?' selected':''}" data-id="${d.message_id}" data-status="${d.status}" onclick="openImagePreview('${d.thumb_url || ''}', '${safeClean}', ${d.message_id})" title="Cliquer pour voir la couverture en grand">
        ${imgH}
        ${bdtH}
        
        <div class="checkmark" onclick="event.stopPropagation(); toggleCardSelection(${d.message_id})" title="${isSel ? 'Désélectionner' : 'Sélectionner pour télécharger'}">✓</div>
        <div class="pin-link ${isPinned ? 'pinned' : ''}" id="btn-read-${d.message_id}" onclick="event.stopPropagation(); addToRead(${d.message_id}, '${d.status}', '${safeOriginal}', ${d.channel})" title="${isPinned ? 'Retirer de la pile à lire' : 'Ajouter à la pile à lire'}">📌</div>
        <div class="exclude-link" onclick="event.stopPropagation(); excludeBD(${d.message_id}, '${safeOriginal}')" title="Exclure cette série des scans">🚫</div>

        <div class="card-info">
          <div class="card-title" data-fn="${d.filename}" onmouseenter="showTip(this.dataset.fn)" onmouseleave="hideTip()" style="display:flex; align-items:center;">${titleHtml}</div>
          <div class="card-meta">${formatFr(d.date.split(' ')[0])} · ${(d.file_size/1024/1024).toFixed(1)} Mo</div>
          <div style="display:flex; gap:5px; align-items:center; flex-wrap:wrap; margin-top:2px;">
              <span class="badge ${d.status}" onclick="event.stopPropagation(); openModal(${d.message_id}, '${safeOriginal}', '${safeClean}', '${safeResults}')" title="Cliquez pour voir/modifier la correspondance">${d.status}</span>
              ${(d.status === 'DOUBLON' || d.status === 'INCERTAIN') && d.everything_results && d.everything_results.length > 0 ? `<button type="button" class="btn" style="padding:1px 6px; font-size:10px; background:#1e293b; color:#38bdf8; border:1px solid #38bdf860; border-radius:8px;" onclick="event.stopPropagation(); compareTelegramWithLocal(${d.message_id})" title="Comparer et feuilleter avec le fichier local">⚖️ Comparer</button>` : ''}
              ${d.is_excluded ? `<span class="badge" style="background:#450a0a; color:#f87171; border:1px solid #ef444480;" title="Exclue : ${d.matched_exclusion || ''}">🚫 Exclue</span>` : ''}
              ${isPinned ? `<span class="badge" id="badge-read-${d.message_id}" style="background:#78350f; color:#fde68a; border:1px solid #f59e0b80; cursor:pointer;" onclick="event.stopPropagation(); addToRead(${d.message_id}, '${d.status}', '${safeOriginal}', ${d.channel})" title="Retirer de la pile à lire">📚 Pile à lire</span>` : `<span id="badge-read-${d.message_id}" style="display:none;"></span>`}
              ${inQueue ? '<span class="badge" style="background:#064e3b; color:#10b981; border:1px solid #10b98140; cursor:default;">🛒 À télécharger</span>' : ''}
          </div>
          <div class="progress-container" id="dl-container-${d.message_id}">
              <div class="progress-bar" id="dl-progress-${d.message_id}"></div>
          </div>
          <div class="dl-status" id="dl-status-${d.message_id}"></div>
        </div>
      </div>`;
    }

    function updateNextPageSentinel() {
      const oldNext = document.getElementById('infinite-scroll-sentinel');
      if (oldNext) oldNext.remove();
      if (currentView !== 'scan' || isScanning || !hasMoreResults) return;

      const isSearch = !!currentSearchQuery;
      const btnId = isSearch ? 'btn-search-next' : 'btn-scan-next';
      const title = isSearch ? 'Résultats Suivants' : 'Charger la suite';
      const iconStyle = isSearch
        ? 'background:linear-gradient(135deg, #8b5cf6, #ec4899); box-shadow:0 4px 14px rgba(139, 92, 246, 0.45);'
        : '';

      const wrapper = document.createElement('div');
      wrapper.id = 'infinite-scroll-sentinel';
      wrapper.className = 'card card-next-page';
      wrapper.title = 'Défiler ou cliquer pour charger la suite';
      wrapper.onclick = () => {
        autoScrollPaused = false;
        document.getElementById(btnId).click();
      };
      wrapper.innerHTML = `
        <div class="card-next-icon" style="${iconStyle}"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><line x1="5" y1="12" x2="19" y2="12"></line><polyline points="12 5 19 12 12 19"></polyline></svg></div>
        <div class="card-next-title">${title}</div>
        <div style="font-size:11px;color:#94a3b8;margin-top:6px;text-align:center;">Défilement auto actif</div>`;
      grid.appendChild(wrapper);
      if (infiniteScrollObserver) {
        infiniteScrollObserver.observe(wrapper);
      }
    }

    function appendSingleComicToGrid(d) {
      updateFilterCounts();
      if (!matchesCurrentFilter(d)) return;
      document.getElementById('no-results').style.display = 'none';
      const temp = document.createElement('div');
      temp.innerHTML = buildCardHtml(d);
      const cardEl = temp.firstElementChild;
      const sentinel = document.getElementById('infinite-scroll-sentinel');
      if (sentinel) {
        grid.insertBefore(cardEl, sentinel);
      } else {
        grid.appendChild(cardEl);
      }
      observeLazyImages(cardEl);
      updateCounter(grid.querySelectorAll('.card[data-id]').length);
    }

    function renderGrid(items) {
      updateFilterCounts();
      const nr = document.getElementById('no-results');
      if (!items.length) { grid.innerHTML=''; nr.style.display='block'; updateCounter(0); return; }
      nr.style.display = 'none';
      
      grid.innerHTML = items.map(buildCardHtml).join('');
      observeLazyImages(grid);
      updateNextPageSentinel();
      updateCounter(items.length);
    }
    
    const COLORS = ['#ef4444','#f97316','#eab308','#22c55e','#14b8a6','#3b82f6','#8b5cf6','#ec4899'];

    function selectAllVisible() {
        document.querySelectorAll('.card').forEach(el => {
            if(el.style.display !== 'none' && el.dataset.id) {
                const id = parseInt(el.dataset.id);
                if (!isNaN(id)) {
                    selected.add(id);
                    el.classList.add('selected');
                    const chk = el.querySelector('.checkmark');
                    if (chk) chk.title = 'Désélectionner';
                }
            }
        });
        updateCounter(DATA.length);
    }
    function deselectAll() {
        clearSelection();
        updateCounter(DATA.length);
        renderGrid(DATA);
    }
    
    function toggleCardSelection(id) {
        if (!id) return;
        const card = document.querySelector(`.card[data-id="${id}"]`);
        const chk = card ? card.querySelector('.checkmark') : null;
        if (selected.has(id)) {
            selected.delete(id);
            if (card) card.classList.remove('selected');
            if (chk) chk.title = 'Sélectionner pour télécharger';
            const item = DATA.find(d => d.message_id === id);
            if (item && toReadList.has(item.filename) && !downloadQueue.some(q => q.message_id === id)) {
                toReadList.delete(item.filename);
                const btn = document.getElementById('btn-read-' + id);
                if (btn) btn.classList.remove('pinned');
            }
        } else {
            selected.add(id);
            if (card) card.classList.add('selected');
            if (chk) chk.title = 'Désélectionner';
        }
        updateCounter(DATA.length);
    }
    
    function toggleCard(el) {
        if (!el || !el.dataset.id) return;
        toggleCardSelection(parseInt(el.dataset.id));
    }
    function updateCounter(vis) {
      const v = vis!==undefined ? vis : document.querySelectorAll('.card:not([style*="display: none"])').length;
      const s = selected.size;
      document.getElementById('counter').textContent=`${v} visible / ${s} sélec.`;
      const btn=document.getElementById('export-btn');
      btn.textContent=`📥 Panier (${s})`;
      btn.disabled=s===0;
    }
    
    function updateGlobalDownloadIndicator() {
        let ind = document.getElementById('global-dl-indicator');
        if(activeDownloadsCount > 0) {
            ind.style.display = 'block';
            ind.innerHTML = `<b style="margin-left:4px;">· ⏳ ${activeDownloadsCount}</b>`;
        } else {
            ind.style.display = 'none';
        }
    }
    
    function addToQueueFromSelection() {
        const toDownload = DATA.filter(d => selected.has(d.message_id));
        if (toDownload.length === 0) return;
        
        toDownload.forEach(d => {
            if (!downloadQueue.find(q => q.message_id === d.message_id)) {
                downloadQueue.push({
                    message_id: d.message_id,
                    channel: d.channel,
                    filename: d.filename,
                    to_read: toReadList.has(d.filename)
                });
            }
        });
        deselectAll();
        updateQueueIndicator();
        savePersistentQueue(true);
        renderGrid(DATA);
    }
    
    function removeFromQueue(msg_id) {
        const qIdx = downloadQueue.findIndex(q => q.message_id === msg_id);
        if (qIdx !== -1) {
            const q = downloadQueue[qIdx];
            if (q.to_read && toReadList.has(q.filename)) {
                toReadList.delete(q.filename);
                const btn = document.getElementById('btn-read-' + msg_id);
                if (btn) btn.classList.remove('pinned');
            }
            downloadQueue.splice(qIdx, 1);
        }
        updateQueueIndicator();
        renderQueueList();
        savePersistentQueue(true);
        renderGrid(DATA);
    }
    
    function toggleSelectAllQueue() {
        if (downloadQueue.length === 0) return;
        const allSelected = downloadQueue.every(q => selectedQueueIds.has(q.message_id));
        if (allSelected) {
            selectedQueueIds.clear();
        } else {
            downloadQueue.forEach(q => selectedQueueIds.add(q.message_id));
        }
        updateQueueIndicator();
        renderQueueList();
    }

    function toggleQueueItemSelection(msg_id, checked) {
        if (checked) {
            selectedQueueIds.add(msg_id);
        } else {
            selectedQueueIds.delete(msg_id);
        }
        updateQueueIndicator();
    }

    function launchQueueItems(toProcess) {
        if (!dlSocket || dlSocket.readyState !== WebSocket.OPEN) {
            showToast("Erreur: WebSocket de téléchargement non connecté.", "error");
            return;
        }
        if (!toProcess || toProcess.length === 0) return;

        // S'assurer que la pause globale est désactivée quand on lance explicitement des téléchargements
        if (isAllDownloadsPaused) {
            isAllDownloadsPaused = false;
            const btn = document.getElementById('btn-pause-all-dl');
            if (btn) {
                btn.innerText = '⏸️ Tout suspendre';
                btn.style.background = '#f59e0b';
            }
        }
        dlSocket.send(JSON.stringify({ action: "resume_all" }));

        const processIds = new Set(toProcess.map(d => d.message_id));
        downloadQueue = downloadQueue.filter(q => !processIds.has(q.message_id));
        processIds.forEach(id => selectedQueueIds.delete(id));

        updateQueueIndicator();
        renderGrid(DATA);

        activeDownloadsCount += toProcess.length;
        updateGlobalDownloadIndicator();

        toProcess.forEach(d => {
            downloadsState[d.message_id] = {
                filename: d.filename,
                channel: d.channel,
                to_read: d.to_read || false,
                status: 'En file d\'attente...',
                current: 0,
                total: 0
            };
            dlSocket.send(JSON.stringify({
                action: "download",
                message_id: d.message_id,
                channel: d.channel,
                filename: d.filename,
                to_read: d.to_read || false
            }));
        });
        savePersistentQueue(true);
        if (document.getElementById('downloads-modal').style.display === 'flex') {
            renderDownloadsModal();
        }
    }

    function startSingleQueuedDownload(msg_id) {
        const item = downloadQueue.find(q => q.message_id === msg_id);
        if (!item) return;
        launchQueueItems([item]);
    }

    function startSelectedQueuedDownloads() {
        const toProcess = downloadQueue.filter(q => selectedQueueIds.has(q.message_id));
        if (toProcess.length === 0) return;
        launchQueueItems(toProcess);
    }

    function startQueuedDownloads() {
        if (downloadQueue.length === 0) return;
        launchQueueItems([...downloadQueue]);
    }

    function renderQueueList() {
        const list = document.getElementById('queue-list');
        if (!list) return;
        list.innerHTML = '';
        if (downloadQueue.length === 0) {
            list.innerHTML = '<div class="help-text">La liste est vide.</div>';
            return;
        }
        
        downloadQueue.forEach(q => {
            const isChecked = selectedQueueIds.has(q.message_id);
            const div = document.createElement('div');
            div.style.cssText = `background:#0f172a; padding:8px 10px; border-radius:6px; border:1px solid ${isChecked ? '#38bdf8' : '#334155'}; font-size:12px; display:flex; justify-content:space-between; align-items:center; gap:8px;`;
            
            const cb = document.createElement('input');
            cb.type = 'checkbox';
            cb.checked = isChecked;
            cb.style.cssText = 'cursor:pointer; width:15px; height:15px; accent-color:#38bdf8; flex-shrink:0;';
            cb.title = 'Sélectionner cette BD pour un lancement groupé';
            cb.onchange = (e) => {
                toggleQueueItemSelection(q.message_id, e.target.checked);
                div.style.borderColor = e.target.checked ? '#38bdf8' : '#334155';
            };

            const info = document.createElement('div');
            info.style.flexGrow = '1';
            info.style.whiteSpace = 'nowrap';
            info.style.overflow = 'hidden';
            info.style.textOverflow = 'ellipsis';
            info.style.cursor = 'pointer';
            info.title = q.filename;
            info.onclick = () => {
                cb.checked = !cb.checked;
                toggleQueueItemSelection(q.message_id, cb.checked);
                div.style.borderColor = cb.checked ? '#38bdf8' : '#334155';
            };
            info.innerHTML = `<span style="color:#e2e8f0;">${q.filename}</span>${q.to_read ? ' <span style="font-size:10px; background:#f59e0b; color:white; padding:1px 4px; border-radius:3px;">À lire</span>' : ''}`;
            
            const btnWrap = document.createElement('div');
            btnWrap.style.cssText = 'display:flex; gap:5px; flex-shrink:0;';

            const btnPlay = document.createElement('button');
            btnPlay.className = 'btn';
            btnPlay.style.cssText = 'background:#22c55e; color:white; border:none; padding:3px 7px; cursor:pointer; font-size:11px; flex-shrink:0;';
            btnPlay.innerText = '▶️';
            btnPlay.title = 'Lancer uniquement ce téléchargement maintenant';
            btnPlay.onclick = () => startSingleQueuedDownload(q.message_id);

            const btn = document.createElement('button');
            btn.className = 'btn';
            btn.style.cssText = 'background:#ef4444; color:white; border:none; padding:3px 6px; cursor:pointer; font-size:10px; flex-shrink:0;';
            btn.innerText = '🗑️';
            btn.title = 'Retirer du panier';
            btn.onclick = () => removeFromQueue(q.message_id);
            
            btnWrap.appendChild(btnPlay);
            btnWrap.appendChild(btn);

            div.appendChild(cb);
            div.appendChild(info);
            div.appendChild(btnWrap);
            list.appendChild(div);
        });
    }

    /* Modale Recherche Manuelle */
    function openModal(msgId, originalFilename, cleanName, autoResultsJson) {
        currentModalMsgId = msgId;
        currentModalOriginal = originalFilename;
        document.getElementById('modal-query').value = (cleanName || '').replace(/@\S+/g, '').trim();
        
        const resultsDiv = document.getElementById('modal-results');
        resultsDiv.innerHTML = '';
        
        let autoResults = [];
        try { if(autoResultsJson) autoResults = JSON.parse(decodeURIComponent(autoResultsJson)); } catch(e){}
        
        if (autoResults && autoResults.length > 0) {
            const title = document.createElement('div');
            title.className = 'help-text';
            title.innerHTML = '<b>Résultats automatiques :</b>';
            title.style.marginBottom = '5px';
            resultsDiv.appendChild(title);
            
            autoResults.forEach(r => {
                const item = document.createElement('div');
                item.className = 'modal-result-item';
                const komgaTag = r.source === 'Komga'
                    ? ` <span style="background:#0284c7;color:white;padding:1px 6px;border-radius:8px;font-size:10px;">🔌 Komga${r.pages ? ' · ' + r.pages + 'p' : ''}</span>`
                    : '';
                item.innerHTML = `<strong>[${r.score}]</strong>${komgaTag} ${r.filename}<br><span style="color:#64748b;font-size:11px;">${r.path}</span>`;
                item.onclick = () => selectManualResult(r);
                resultsDiv.appendChild(item);
            });
            
            const sep = document.createElement('div');
            sep.style.borderTop = '1px solid #334155';
            sep.style.margin = '10px 0';
            resultsDiv.appendChild(sep);
        } else {
            resultsDiv.innerHTML = '<div class="help-text">Aucun résultat automatique. Cherchez ci-dessus.</div>';
        }
        
        document.getElementById('search-modal').style.display = 'flex';
    }

    async function executeModalSearch() {
        const query = document.getElementById('modal-query').value.trim();
        const btn = document.getElementById('modal-search-btn');
        const resultsDiv = document.getElementById('modal-results');
        btn.innerText = "⏳...";
        btn.disabled = true;
        resultsDiv.innerHTML = '<div class="help-text">Recherche sur le disque (Everything)...</div>';
        try {
            const res = await fetch(`/api/everything?q=${encodeURIComponent(query)}&original=${encodeURIComponent(currentModalOriginal)}`);
            const results = await res.json();
            resultsDiv.innerHTML = '';
            if (!results || results.length === 0) {
                resultsDiv.innerHTML = '<div class="help-text" style="padding:10px; color:#cbd5e1;">Aucun résultat trouvé sur le disque.<br><span style="font-size:11px; color:#94a3b8;">Astuce : Essayez de taper uniquement le nom de la série (ex: "Astérix" ou "Tintin").</span></div>';
            } else {
                const header = document.createElement('div');
                header.className = 'help-text';
                header.style.marginBottom = '6px';
                header.innerHTML = `<b>${results.length} correspondance(s) trouvée(s) :</b> <span style="font-size:11px; color:#94a3b8;">(cliquez pour sélectionner ce doublon)</span>`;
                resultsDiv.appendChild(header);

                results.forEach(r => {
                    const item = document.createElement('div');
                    item.className = 'modal-result-item';
                    const scoreColor = r.score >= 80 ? '#22c55e' : (r.score >= 50 ? '#f59e0b' : '#94a3b8');
                    item.innerHTML = `<div style="display:flex; justify-content:space-between; align-items:center;">
                        <span style="font-weight:600; color:#f1f5f9;">${r.filename}</span>
                        <span style="background:${scoreColor}22; color:${scoreColor}; border:1px solid ${scoreColor}60; padding:2px 6px; border-radius:4px; font-size:11px; font-weight:700;">${r.score}%</span>
                    </div>
                    <div style="color:#64748b; font-size:11px; margin-top:3px; word-break:break-all;">${r.path}</div>`;
                    item.onclick = () => selectManualResult(r);
                    resultsDiv.appendChild(item);
                });
            }
        } catch (e) {
            resultsDiv.innerHTML = '<div class="help-text" style="color:#ef4444;">Erreur Everything : Vérifiez que le serveur HTTP Everything est bien actif sur le port configuré.</div>';
        }
        btn.innerText = "Chercher";
        btn.disabled = false;
    }
    
    
    function selectManualResult(result) {
        const item = DATA.find(d => d.message_id === currentModalMsgId);
        if (item) {
            item.status = 'DOUBLON';
            item.everything_results = [result];
        }
        const card = document.querySelector(`.card[data-id="${currentModalMsgId}"]`);
        if(card) {
            card.dataset.status = 'DOUBLON';
            const badge = card.querySelector('.badge');
            if(badge) {
                badge.className = 'badge DOUBLON';
                badge.innerText = 'DOUBLON (Manuel)';
            }
            const btn = document.getElementById('btn-read-' + currentModalMsgId);
            if(btn) {
                btn.style.display = 'flex';
                // Update onclick params
                btn.onclick = (e) => { e.stopPropagation(); addToRead(currentModalMsgId, 'DOUBLON', item.filename, item.channel); };
            }
        }
        closeModal('search-modal');
    }
    function resetManualResult() {
        const card = document.querySelector(`.card[data-id="${currentModalMsgId}"]`);
        if(card) {
            const badge = card.querySelector('.badge');
            if(badge) {
                const origStatus = card.dataset.status;
                badge.className = 'badge ' + origStatus;
                badge.innerText = origStatus;
            }
        }
        closeModal('search-modal');
    }

    /* === VUE PLEIN ECRAN : DOUBLONS LOCAUX (TOUS DOSSIERS + KOMGA) === */
    let compareSides = [null, null];
    let lastDupGroups = [];

    function toggleDuplicatesView() {
        if (currentView === 'duplicates') {
            goBack();
        } else {
            switchView('duplicates');
            loadLocalDuplicates();
        }
    }

    function openLocalDuplicatesModal() {
        toggleDuplicatesView();
    }

    async function loadLocalDuplicates() {
        const viewEl = document.getElementById('duplicates-view');
        if (!viewEl) return;
        const q = document.getElementById('dups-search-input')?.value.trim() || '';
        const filterScope = document.getElementById('dups-scope-select')?.value || 'ALL';

        viewEl.innerHTML = `
            <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px;">
                <h2 style="color:#38bdf8; margin:0; font-size:1.15rem;">⚖️ Doublons Locaux (Tous dossiers BD + Komga)</h2>
                <div style="display:flex; gap:8px; flex-wrap:wrap; flex:1; max-width:650px;">
                    <input type="text" id="dups-search-input" value="${escAttr(q)}" placeholder="Filtrer par série (ex: Astérix, Blacksad)..." style="flex:1; min-width:170px;" onkeydown="if(event.key==='Enter') loadLocalDuplicates()">
                    <select id="dups-scope-select" onchange="renderDuplicateGroups()" style="padding:6px 10px;border-radius:4px;border:1px solid #475569;background:#0f172a;color:white;font-size:12px;">
                        <option value="ALL" ${filterScope==='ALL'?'selected':''}>Tous les doublons</option>
                        <option value="KOMGA" ${filterScope==='KOMGA'?'selected':''}>Avec métadonnées Komga</option>
                        <option value="CROSS" ${filterScope==='CROSS'?'selected':''}>Téléchargements ↔ Bibliothèque</option>
                    </select>
                    <button type="button" class="btn btn-primary" onclick="loadLocalDuplicates()">🔍 Analyser</button>
                </div>
            </div>
            <div id="dups-groups-list" style="display:flex; flex-direction:column; gap:10px;">
                <div class="help-text">Analyse de tous les dossiers BD + Komga en cours...</div>
            </div>`;

        try {
            const res = await fetch(`/api/local_duplicates?q=${encodeURIComponent(q)}`);
            const data = await res.json();
            lastDupGroups = data.groups || [];
            renderDuplicateGroups();
        } catch (e) {
            const listEl = document.getElementById('dups-groups-list');
            if (listEl) listEl.innerHTML = '<div class="help-text" style="color:#ef4444;">Erreur lors de la recherche des doublons.</div>';
        }
    }

    function renderDuplicateGroups() {
        const listEl = document.getElementById('dups-groups-list');
        if (!listEl) return;
        const scope = document.getElementById('dups-scope-select')?.value || 'ALL';
        let groups = lastDupGroups;
        if (scope === 'KOMGA') {
            groups = groups.filter(g => g.files.some(f => f.source === 'Komga'));
        } else if (scope === 'CROSS') {
            groups = groups.filter(g => {
                const paths = g.files.map(f => f.full_path.toLowerCase());
                return paths.some(p => p.includes('téléchargements')) && paths.some(p => !p.includes('téléchargements'));
            });
        }

        if (groups.length === 0) {
            listEl.innerHTML = '<div class="help-text">Aucun doublon détecté pour ce filtre.</div>';
            return;
        }
        lastRenderedDupGroups = groups;
        listEl.innerHTML = `<div style="font-size:12px; color:#94a3b8; margin-bottom:2px;">${groups.length} groupe(s) de doublons trouvé(s) :</div>` + groups.map((g, gIdx) => {
            const tomeTxt = g.tome !== null && g.tome !== undefined ? ` · T${String(g.tome).padStart(2, '0')}` : '';
            const hasMulti = g.files.length > 2;
            const filesHtml = g.files.map((f, fIdx) => {
                const mb = (f.size / 1024 / 1024).toFixed(1);
                const kgTag = f.source === 'Komga' ? `<span style="background:#0284c7;color:white;padding:1px 5px;border-radius:6px;font-size:10px;margin-right:4px;">🔌 Komga${f.pages ? ' ' + f.pages + 'p' : ''}</span>` : '';
                const cbHtml = hasMulti
                    ? `<input type="checkbox" class="dup-cb-${gIdx}" value="${fIdx}" ${fIdx < 2 ? 'checked' : ''} onchange="onDupGroupCheck(${gIdx}, this)" style="width:15px;height:15px;accent-color:#38bdf8;cursor:pointer;flex-shrink:0;" title="Choisir 2 fichiers à comparer">`
                    : '';
                return `<div style="display:flex; justify-content:space-between; align-items:center; gap:8px; font-size:12px; padding:4px 0; border-top:1px solid #1e293b;">
                    <div style="display:flex; align-items:center; gap:8px; min-width:0;">
                        ${cbHtml}
                        <span style="color:#e2e8f0; word-break:break-all;">${kgTag}<b>[${f.ext}]</b> ${escAttr(f.full_path)}</span>
                    </div>
                    <span style="color:#38bdf8; white-space:nowrap; font-weight:600;">${mb} Mo</span>
                </div>`;
            }).join('');
            return `<div style="background:#1e293b; border:1px solid #334155; border-radius:8px; padding:10px 12px;">
                <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:6px; flex-wrap:wrap;">
                    <div style="font-weight:700; color:#f8fafc; font-size:13px;">📚 ${escAttr(g.series)}${tomeTxt} <span style="color:#f59e0b;">(${g.files.length} fichiers)</span>${hasMulti ? ' <span style="font-size:11px;color:#94a3b8;font-weight:normal;">(cochez-en 2)</span>' : ''}</div>
                    <button type="button" class="btn btn-primary" style="padding:4px 10px; font-size:11px;" onclick="compareSelectedInGroup(${gIdx})">⚖️ Comparer & Feuilleter</button>
                </div>
                ${filesHtml}
            </div>`;
        }).join('');
    }

    let lastRenderedDupGroups = [];

    function onDupGroupCheck(gIdx, el) {
        const checked = Array.from(document.querySelectorAll(`.dup-cb-${gIdx}:checked`));
        if (checked.length > 2) {
            const firstOther = checked.find(cb => cb !== el);
            if (firstOther) firstOther.checked = false;
        }
    }

    function compareSelectedInGroup(gIdx) {
        const g = lastRenderedDupGroups[gIdx];
        if (!g || !g.files || g.files.length < 2) return;
        if (g.files.length === 2) {
            compareTwoLocalFiles(g.files[0].full_path, g.files[1].full_path);
            return;
        }
        const checked = Array.from(document.querySelectorAll(`.dup-cb-${gIdx}:checked`)).map(cb => parseInt(cb.value));
        if (checked.length !== 2) {
            showToast('Veuillez cocher exactement 2 BD à comparer.', 'warning');
            return;
        }
        compareTwoLocalFiles(g.files[checked[0]].full_path, g.files[checked[1]].full_path);
    }

    /* === VUE PLEIN ECRAN : FILE D'ATTENTE A SCRAPPER / CLASSER === */
    let scrapViewMode = localStorage.getItem('scrapViewMode') || 'grid';
    let scrapSortOrder = localStorage.getItem('scrapSortOrder') || 'alpha_asc';
    let scrapEroticFilter = 'safe'; // 'safe' (défaut à l'ouverture), 'erotic', 'all'
    let scrapSelectedPaths = new Set();
    let scrapLastCheckedPath = null;
    let lastUnscrapedItems = [];
    const SCRAP_PAGE_SIZE = 60;
    let scrapRenderLimit = SCRAP_PAGE_SIZE;
    let _scrapSortedFiltered = [];

    function toggleScrapView() {
        if (currentView === 'scrap') {
            goBack();
        } else {
            switchView('scrap');
            loadUnscrapedBds();
        }
    }

    function setScrapViewMode(mode) {
        scrapViewMode = mode;
        localStorage.setItem('scrapViewMode', mode);
        renderUnscrapedBds();
    }

    function setScrapSortOrder(order) {
        scrapSortOrder = order || 'alpha_asc';
        localStorage.setItem('scrapSortOrder', scrapSortOrder);
        scrapRenderLimit = SCRAP_PAGE_SIZE;
        renderUnscrapedBds();
    }

    async function loadUnscrapedBds() {
        const viewEl = document.getElementById('scrap-view');
        if (!viewEl) return;
        const q = document.getElementById('scrap-search-input')?.value.trim() || '';
        scrapRenderLimit = SCRAP_PAGE_SIZE;
        viewEl.innerHTML = `<div style="color:#94a3b8; padding:20px;">⏳ Chargement des BD non scrappées...</div>`;
        try {
            const res = await fetch(`/api/unscraped_bds?q=${encodeURIComponent(q)}`);
            const data = await res.json();
            lastUnscrapedItems = data.items || [];
            renderUnscrapedBds(q);
        } catch (e) {
            viewEl.innerHTML = `<div style="color:#ef4444; padding:20px;">Erreur lors du chargement des BD à scrapper.</div>`;
        }
    }

    function setScrapEroticFilter(mode) {
        scrapEroticFilter = mode;
        scrapRenderLimit = SCRAP_PAGE_SIZE;
        renderUnscrapedBds();
    }

    function toggleScrapSelect(path, checked, ev) {
        if (!path) return;
        const list = window._scrapFilteredPaths || [];
        if (ev && ev.shiftKey && scrapLastCheckedPath && list.length) {
            const i1 = list.indexOf(scrapLastCheckedPath);
            const i2 = list.indexOf(path);
            if (i1 !== -1 && i2 !== -1) {
                const start = Math.min(i1, i2);
                const end = Math.max(i1, i2);
                for (let k = start; k <= end; k++) {
                    if (checked) scrapSelectedPaths.add(list[k]);
                    else scrapSelectedPaths.delete(list[k]);
                }
                scrapLastCheckedPath = path;
                const sy = window.scrollY;
                renderUnscrapedBds();
                window.scrollTo(0, sy);
                return;
            }
        }
        if (checked) scrapSelectedPaths.add(path);
        else scrapSelectedPaths.delete(path);
        scrapLastCheckedPath = path;
        const sy = window.scrollY;
        renderUnscrapedBds();
        window.scrollTo(0, sy);
    }

    function clearScrapSelection() {
        scrapSelectedPaths.clear();
        scrapLastCheckedPath = null;
        renderUnscrapedBds();
    }

    function cancelScrapConvertToCbz() {
        if (!window._scrapConvertingCbz) return;
        window._scrapCancelConvert = true;
        const btn = document.getElementById('scrap-cancel-cbz-btn');
        if (btn) {
            btn.disabled = true;
            btn.textContent = '⏹ Annulation...';
        }
        showToast('⏹ Annulation demandée (arrêt après les fichiers en cours)...', 'info');
    }

    async function convertSelectedScrapToCbz() {
        if (window._scrapConvertingCbz) return;
        const allSel = Array.from(scrapSelectedPaths);
        const cbrPaths = allSel.filter(p => /\.(cbr|rar)$/i.test(p));
        if (!cbrPaths.length) {
            showToast('ℹ️ Aucun fichier CBR/RAR dans la sélection.', 'info');
            return;
        }
        window._scrapConvertingCbz = true;
        window._scrapCancelConvert = false;
        window._scrapConvertProgress = { done: 0, total: cbrPaths.length };
        // Libère immédiatement les connexions HTTP occupées par les miniatures en attente de chargement
        document.querySelectorAll('#scrap-view img.lazy-cover:not(.loaded)').forEach(img => {
            if (img.getAttribute('src')) {
                img.dataset.src = img.getAttribute('src');
                img.removeAttribute('src');
            }
        });
        renderUnscrapedBds();
        let okCount = 0;
        let errCount = 0;
        const queue = cbrPaths.slice();
        const CONCURRENCY = Math.min(2, queue.length);
        try {
            async function worker() {
                while (queue.length > 0 && !window._scrapCancelConvert) {
                    const p = queue.shift();
                    try {
                        const res = await fetch('/api/scrap/convert_cbz', {
                            method: 'POST',
                            headers: {'Content-Type': 'application/json'},
                            body: JSON.stringify({ paths: [p] })
                        });
                        const d = await res.json();
                        if (d.status === 'ok' && d.converted && d.converted.length) {
                            const hit = d.converted[0];
                            const pLow = p.toLowerCase();
                            lastUnscrapedItems.forEach(it => {
                                if ((it.full_path || '').toLowerCase() === pLow) {
                                    it.full_path = hit.new_path;
                                    it.filename = hit.new_filename;
                                    it.ext = 'CBZ';
                                    if (hit.size) it.size = hit.size;
                                }
                            });
                            okCount++;
                        } else if (d.errors && d.errors.length) {
                            errCount++;
                        }
                    } catch (e) {
                        errCount++;
                    }
                    scrapSelectedPaths.delete(p);
                    window._scrapConvertProgress.done++;
                    const done = window._scrapConvertProgress.done;
                    const total = window._scrapConvertProgress.total;
                    const pct = total > 0 ? Math.round((done / total) * 100) : 0;
                    const btn = document.getElementById('scrap-convert-cbz-btn');
                    if (btn) {
                        const rem = Array.from(scrapSelectedPaths).filter(x => /\.(cbr|rar)$/i.test(x)).length;
                        btn.textContent = `⏳ Conversion (${rem} restant(s))...`;
                        const progSpan = btn.previousElementSibling;
                        if (progSpan && progSpan.tagName === 'SPAN') {
                            progSpan.textContent = `⏳ ${done}/${total} (${pct}%)`;
                        }
                    }
                }
            }
            await Promise.all(Array.from({ length: CONCURRENCY }, () => worker()));
            if (window._scrapCancelConvert) {
                const msg = `⏹ Conversion annulée (${okCount} CBR converti(s)` + (errCount ? `, ${errCount} erreur(s)` : '') + ')';
                showToast(msg, 'warning');
            } else {
                const msg = `✅ ${okCount} CBR converti(s) en CBZ` + (errCount ? ` (${errCount} erreur(s))` : '');
                showToast(msg, errCount ? 'warning' : 'success');
            }
        } finally {
            window._scrapConvertingCbz = false;
            window._scrapCancelConvert = false;
            window._scrapConvertProgress = null;
            scrapLastCheckedPath = null;
            const sy = window.scrollY;
            renderUnscrapedBds();
            window.scrollTo(0, sy);
        }
    }

    async function deleteSelectedScrapBds() {
        if (window._scrapConvertingCbz) return;
        const paths = Array.from(scrapSelectedPaths);
        if (!paths.length) return;
        const previewNames = paths.slice(0, 5).map(p => '• ' + escAttr(p.split(/[\\/]/).pop())).join('\n');
        const moreTxt = paths.length > 5 ? `\n...et ${paths.length - 5} autre(s)` : '';
        const choice = await customConfirm(`Supprimer définitivement ${paths.length} BD sélectionnée(s) ?\n\n<span style="font-size:12px;color:#cbd5e1;">${previewNames}${moreTxt}</span>`);
        if (choice !== 'continue') return;

        let okCount = 0;
        let errCount = 0;
        const deletedLow = new Set();
        const queue = paths.slice();
        async function worker() {
            while (queue.length > 0) {
                const p = queue.shift();
                try {
                    const r = await fetch('/api/delete_local_file', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({ path: p })
                    });
                    const res = await r.json();
                    if (res.status === 'ok') {
                        okCount++;
                        deletedLow.add(p.toLowerCase());
                        scrapSelectedPaths.delete(p);
                    } else {
                        errCount++;
                    }
                } catch (e) {
                    errCount++;
                }
            }
        }
        await Promise.all(Array.from({ length: Math.min(4, queue.length) }, () => worker()));
        if (deletedLow.size > 0) {
            lastUnscrapedItems = (lastUnscrapedItems || []).filter(it => !deletedLow.has((it.full_path || '').toLowerCase()));
        }
        scrapLastCheckedPath = null;
        const sy = window.scrollY;
        renderUnscrapedBds();
        window.scrollTo(0, sy);
        const msg = `🗑️ ${okCount} BD supprimée(s)` + (errCount ? ` (${errCount} erreur(s))` : '');
        showToast(msg, errCount ? 'warning' : 'success');
    }

    async function applyScrapErotic(paths, erotic) {
        if (!paths || !paths.length) return;
        try {
            const res = await fetch('/api/scrap/toggle_erotic', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({ paths, erotic })
            });
            const d = await res.json();
            if (d.status === 'ok') {
                const setLow = new Set(paths.map(p => p.toLowerCase()));
                lastUnscrapedItems.forEach(it => {
                    if (setLow.has((it.full_path || '').toLowerCase())) it.erotic = erotic;
                });
                paths.forEach(p => scrapSelectedPaths.delete(p));
                renderUnscrapedBds();
                showToast(erotic ? `🔞 ${paths.length} BD classée(s) en érotique` : `🟢 ${paths.length} BD retirée(s) des érotiques`, 'success');
            }
        } catch (e) {
            showToast('❌ Erreur mise à jour érotique', 'error');
        }
    }

    function renderUnscrapedBds(preservedQ) {
        const viewEl = document.getElementById('scrap-view');
        if (!viewEl) return;
        const q = preservedQ !== undefined ? preservedQ : (document.getElementById('scrap-search-input')?.value.trim() || '');
        const isGrid = scrapViewMode === 'grid';
        const btnStyle = (active, activeColor = '#3b82f6') => active
            ? `background:${activeColor};color:white;border:1px solid ${activeColor};`
            : 'background:#1e293b;color:#94a3b8;border:1px solid #334155;';

        const eroticCount = lastUnscrapedItems.filter(r => r.erotic).length;
        const safeCount = lastUnscrapedItems.length - eroticCount;
        const filteredItems = (scrapEroticFilter === 'erotic'
            ? lastUnscrapedItems.filter(r => r.erotic)
            : (scrapEroticFilter === 'safe' ? lastUnscrapedItems.filter(r => !r.erotic) : lastUnscrapedItems)
        ).slice();

        filteredItems.sort((a, b) => {
            if (scrapSortOrder === 'alpha_desc') {
                return (b.filename || '').localeCompare(a.filename || '', 'fr', { sensitivity: 'base' });
            }
            if (scrapSortOrder === 'date_asc') {
                return (a.mtime || 0) - (b.mtime || 0);
            }
            if (scrapSortOrder === 'date_desc') {
                return (b.mtime || 0) - (a.mtime || 0);
            }
            if (scrapSortOrder === 'size_desc') {
                return (b.size || 0) - (a.size || 0);
            }
            if (scrapSortOrder === 'size_asc') {
                return (a.size || 0) - (b.size || 0);
            }
            return (a.filename || '').localeCompare(b.filename || '', 'fr', { sensitivity: 'base' });
        });

        _scrapSortedFiltered = filteredItems;
        window._scrapFilteredPaths = filteredItems.map(r => r.full_path);

        const selCbrCount = Array.from(scrapSelectedPaths).filter(p => /\.(cbr|rar)$/i.test(p)).length;
        const convProg = window._scrapConvertProgress;
        const convPct = convProg && convProg.total > 0 ? Math.round((convProg.done / convProg.total) * 100) : 0;
        const selBarHtml = scrapSelectedPaths.size > 0 ? `
            <div style="position:sticky; top:60px; z-index:40; display:flex; align-items:center; gap:8px; flex-wrap:wrap; background:#1e1b4bf2; backdrop-filter:blur(6px); border:1px solid #8b5cf680; padding:8px 12px; border-radius:8px; box-shadow:0 4px 16px rgba(0,0,0,0.45);">
                <span style="color:#e9d5ff; font-size:12px; font-weight:600;">${scrapSelectedPaths.size} sélectionnée(s)</span>
                ${convProg ? `<span style="color:#38bdf8; font-size:12px; font-weight:600;">⏳ ${convProg.done}/${convProg.total} (${convPct}%)</span>` : ''}
                ${selCbrCount > 0 ? `<button type="button" class="btn" id="scrap-convert-cbz-btn" onclick="convertSelectedScrapToCbz()" ${window._scrapConvertingCbz ? 'disabled' : ''} style="padding:4px 10px; font-size:11px; background:#0284c7; color:white; border:none;" title="Convertir les CBR sélectionnés en CBZ sur place">${window._scrapConvertingCbz ? `⏳ Conversion (${selCbrCount} restant(s))...` : `📦 Convertir en CBZ (${selCbrCount})`}</button>` : ''}
                ${window._scrapConvertingCbz ? `<button type="button" class="btn" id="scrap-cancel-cbz-btn" onclick="cancelScrapConvertToCbz()" ${window._scrapCancelConvert ? 'disabled' : ''} style="padding:4px 10px; font-size:11px; background:#dc2626; color:white; border:none;" title="Arrêter la file de conversion après les fichiers en cours">${window._scrapCancelConvert ? '⏹ Annulation...' : '⏹ Annuler'}</button>` : ''}
                <button type="button" class="btn" onclick="applyScrapErotic(Array.from(scrapSelectedPaths), true)" style="padding:4px 10px; font-size:12px; background:#be185d; color:white; border:none;" title="Classer en 🔞">🔞</button>
                <button type="button" class="btn" onclick="applyScrapErotic(Array.from(scrapSelectedPaths), false)" style="padding:4px 10px; font-size:12px; background:#0f766e; color:white; border:none;" title="Repasser en standard">🟢</button>
                <button type="button" class="btn" onclick="deleteSelectedScrapBds()" ${window._scrapConvertingCbz ? 'disabled' : ''} style="padding:4px 10px; font-size:11px; background:#991b1b; color:white; border:none;" title="Supprimer définitivement les BD sélectionnées">🗑️ Supprimer (${scrapSelectedPaths.size})</button>
                <button type="button" class="btn" onclick="clearScrapSelection()" style="padding:4px 10px; font-size:11px; background:#334155; color:#cbd5e1; border:none;">✖ Tout décocher</button>
            </div>` : '';

        const headerHtml = `
            <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px;">
                <h2 style="color:#a78bfa; margin:0; font-size:1.15rem;">🏷️ BD en attente de scrap / classement (${filteredItems.length})</h2>
                <div style="display:flex; gap:6px; flex-wrap:wrap; align-items:center;">
                    <input type="text" id="scrap-search-input" value="${escAttr(q)}" placeholder="Filtrer par titre..." style="min-width:160px; width:200px;" onkeydown="if(event.key==='Enter') loadUnscrapedBds()">
                    <button type="button" class="btn btn-primary" onclick="loadUnscrapedBds()">🔍</button>
                    <select id="scrap-sort-select" onchange="setScrapSortOrder(this.value)" title="Ordre d'affichage" style="background:#1e293b; color:#e2e8f0; border:1px solid #334155; border-radius:6px; padding:5px 8px; font-size:12px;">
                        <option value="alpha_asc" ${scrapSortOrder==='alpha_asc' ? 'selected' : ''}>🔤 A → Z</option>
                        <option value="alpha_desc" ${scrapSortOrder==='alpha_desc' ? 'selected' : ''}>🔤 Z → A</option>
                        <option value="date_asc" ${scrapSortOrder==='date_asc' ? 'selected' : ''}>🕒 Plus ancienne → récente</option>
                        <option value="date_desc" ${scrapSortOrder==='date_desc' ? 'selected' : ''}>🕒 Plus récente → ancienne</option>
                        <option value="size_desc" ${scrapSortOrder==='size_desc' ? 'selected' : ''}>💾 Plus lourde → légère</option>
                        <option value="size_asc" ${scrapSortOrder==='size_asc' ? 'selected' : ''}>💾 Plus légère → lourde</option>
                    </select>
                    <button type="button" class="btn" onclick="setScrapEroticFilter('safe')" style="padding:5px 9px; font-size:12px; ${btnStyle(scrapEroticFilter==='safe', '#0f766e')}" title="Afficher les BD standard">🟢 Standard (${safeCount})</button>
                    <button type="button" class="btn" onclick="setScrapEroticFilter('erotic')" style="padding:5px 9px; font-size:12px; ${btnStyle(scrapEroticFilter==='erotic', '#be185d')}" title="Afficher uniquement 🔞">🔞 (${eroticCount})</button>
                    <button type="button" class="btn" onclick="setScrapEroticFilter('all')" style="padding:5px 9px; font-size:12px; ${btnStyle(scrapEroticFilter==='all')}" title="Afficher toutes les BD">📚 Tout (${lastUnscrapedItems.length})</button>
                    <button type="button" class="btn" onclick="setScrapViewMode('list')" style="padding:5px 10px; font-size:12px; ${btnStyle(!isGrid)}">☰ Liste</button>
                    <button type="button" class="btn" onclick="setScrapViewMode('grid')" style="padding:5px 10px; font-size:12px; ${btnStyle(isGrid)}">⊞ Grille</button>
                </div>
            </div>${selBarHtml}`;

        if (!filteredItems.length) {
            const emptyMsg = scrapEroticFilter === 'erotic'
                ? '🔞 Aucune BD marquée comme érotique.'
                : '🎉 Aucune BD en attente de classement !';
            viewEl.innerHTML = headerHtml + `<div class="help-text" style="padding:30px; text-align:center;">${emptyMsg}</div>`;
            return;
        }

        const visibleItems = filteredItems.slice(0, scrapRenderLimit);
        const itemsHtml = visibleItems.map(r => _buildScrapItemHtml(r, isGrid)).join('');
        const containerHtml = isGrid
            ? `<div id="scrap-items-container" class="grid" style="padding:0;">${itemsHtml}</div>`
            : `<div id="scrap-items-container" style="display:flex; flex-direction:column; gap:8px;">${itemsHtml}</div>`;
        const hasMore = visibleItems.length < filteredItems.length;
        const sentinelHtml = hasMore
            ? `<div id="scrap-lazy-sentinel" style="text-align:center; padding:18px; color:#94a3b8; font-size:12px;">⏳ Chargement progressif (${visibleItems.length} / ${filteredItems.length})... <button type="button" class="btn" onclick="showAllScrapItems()" style="margin-left:10px; padding:3px 9px; font-size:11px; background:#334155; color:#e2e8f0; border:none;">Tout afficher</button></div>`
            : '';
        viewEl.innerHTML = headerHtml + containerHtml + sentinelHtml;
        observeLazyImages(viewEl);
        _observeScrapSentinel();
    }

    function _buildScrapItemHtml(r, isGrid) {
        const cleanName = r.filename.replace(/_/g, ' ').replace(/\.(cbz|cbr)$/i, '');
        const coverUrl = `/api/local_cover?path=${encodeURIComponent(r.full_path)}`;
        const thumbUrl = `${coverUrl}&thumb=1`;
        const sizeStr = (r.size / 1024 / 1024).toFixed(1) + ' Mo';
        const isSel = scrapSelectedPaths.has(r.full_path);
        if (isGrid) {
            const tomeBadge = r.parsed && r.parsed.tome !== null ? `<span class="badge" style="background:#1e293b; color:#38bdf8; border:1px solid #38bdf840;">T${String(r.parsed.tome).padStart(2,'0')}</span>` : '';
            return `<div class="card" data-path="${escAttr(r.full_path)}" onclick="if(event.target.closest('button,input,a'))return; toggleScrapSelect(this.dataset.path, !scrapSelectedPaths.has(this.dataset.path), event)" style="cursor:pointer; ${isSel ? 'outline:2px solid #ec4899;' : ''}">
                <input type="checkbox" ${isSel ? 'checked' : ''} data-path="${escAttr(r.full_path)}" onclick="event.stopPropagation(); toggleScrapSelect(this.dataset.path, this.checked, event)" title="Sélectionner" style="position:absolute; top:7px; left:7px; z-index:12; width:17px; height:17px; accent-color:#ec4899; cursor:pointer;">
                <button type="button" data-path="${escAttr(r.full_path)}" data-cover="${escAttr(coverUrl)}" data-title="${escAttr(cleanName)}" onclick="event.stopPropagation(); openLocalArchivePreview(this.dataset.path, this.dataset.title, this.dataset.cover)" title="Voir en grand et feuilleter" style="position:absolute; top:7px; right:7px; z-index:12; background:rgba(15,23,42,0.82); color:#f8fafc; border:1px solid #475569; border-radius:6px; padding:2px 6px; font-size:12px; line-height:1.2; cursor:zoom-in;">🔍</button>
                <img class="cover lazy-cover" data-src="${escAttr(thumbUrl)}" alt="" onload="this.classList.add('loaded')" onerror="this.style.display='none';this.nextElementSibling.style.display='flex'">
                <div class="cover" style="display:none;flex-direction:column;align-items:center;justify-content:center;color:#64748b;background:#0f172a;"><span style="font-size:2.2rem;opacity:0.6;">📚</span><span style="font-size:11px;margin-top:6px;">${r.ext}</span></div>
                <div class="card-info">
                    <div class="card-title" data-fn="${escAttr(r.full_path)}" onmouseenter="showTip(this.dataset.fn)" onmouseleave="hideTip()">
                        <span style="font-size:9px; background:#334155; padding:2px 4px; border-radius:4px; margin-right:4px;">${r.ext}</span>${escAttr(cleanName)}
                    </div>
                    <div class="card-meta">${sizeStr}</div>
                    <div class="card-meta" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${escAttr(r.path)}">${escAttr(r.path)}</div>
                    <div style="display:flex; gap:5px; align-items:center; margin-top:4px; flex-wrap:wrap;">
                        ${tomeBadge}
                        <button type="button" class="btn" style="padding:3px 7px; font-size:10px; background:#0284c7; color:white; border:none;" data-path="${escAttr(r.full_path)}" data-name="${escAttr(r.filename)}" onclick="event.stopPropagation(); openOrganizeModal(this.dataset.path, this.dataset.name)">🏷️ Scrapper & Classer</button>
                    </div>
                </div>
            </div>`;
        }
        return `<div data-path="${escAttr(r.full_path)}" onclick="if(event.target.closest('button,input,a'))return; toggleScrapSelect(this.dataset.path, !scrapSelectedPaths.has(this.dataset.path), event)" style="display:flex; align-items:center; background:#1e293b; padding:10px 14px; border-radius:6px; border-left:4px solid ${r.erotic ? '#ec4899' : '#8b5cf6'}; gap:12px; cursor:pointer; ${isSel ? 'outline:2px solid #ec4899;' : ''}">
            <input type="checkbox" ${isSel ? 'checked' : ''} data-path="${escAttr(r.full_path)}" onclick="event.stopPropagation(); toggleScrapSelect(this.dataset.path, this.checked, event)" title="Sélectionner" style="width:17px; height:17px; accent-color:#ec4899; cursor:pointer; flex-shrink:0;">
            <img class="lazy-cover" data-src="${escAttr(thumbUrl)}" alt="" onload="this.classList.add('loaded')" onerror="this.style.display='none'" style="width:42px; height:56px; object-fit:cover; object-position:left center; border-radius:4px; background:#0f172a; flex-shrink:0;">
            <div style="flex:1; min-width:0;">
                <div style="font-weight:bold; color:white; font-size:13px;"><span style="font-size:9px; background:#334155; padding:2px 4px; border-radius:4px; margin-right:5px;">${r.ext}</span>${escAttr(cleanName)}</div>
                <div style="color:#94a3b8; font-size:11px; margin-top:2px; word-break:break-all;">${escAttr(r.path)}</div>
            </div>
            <div style="color:#94a3b8; font-size:12px; min-width:60px; text-align:right;">${sizeStr}</div>
            <button type="button" class="btn" data-path="${escAttr(r.full_path)}" data-cover="${escAttr(coverUrl)}" data-title="${escAttr(cleanName)}" onclick="event.stopPropagation(); openLocalArchivePreview(this.dataset.path, this.dataset.title, this.dataset.cover)" title="Voir en grand et feuilleter" style="padding:5px 8px; font-size:12px; background:#334155; color:#f8fafc; border:none; cursor:zoom-in; flex-shrink:0;">🔍</button>
            <button type="button" class="btn" style="padding:5px 10px; font-size:11px; background:#0284c7; color:white; border:none;" data-path="${escAttr(r.full_path)}" data-name="${escAttr(r.filename)}" onclick="event.stopPropagation(); openOrganizeModal(this.dataset.path, this.dataset.name)">🏷️ Scrapper & Classer</button>
        </div>`;
    }

    const _scrapSentinelObserver = ('IntersectionObserver' in window) ? new IntersectionObserver((entries) => {
        entries.forEach(entry => {
            if (entry.isIntersecting) {
                _appendMoreScrapItems();
            }
        });
    }, { rootMargin: '400px 0px', threshold: 0.01 }) : null;

    function _observeScrapSentinel() {
        if (!_scrapSentinelObserver) return;
        _scrapSentinelObserver.disconnect();
        const sentinel = document.getElementById('scrap-lazy-sentinel');
        if (sentinel) _scrapSentinelObserver.observe(sentinel);
    }

    function _appendMoreScrapItems() {
        const container = document.getElementById('scrap-items-container');
        if (!container || scrapRenderLimit >= _scrapSortedFiltered.length) return;
        const isGrid = scrapViewMode === 'grid';
        const nextItems = _scrapSortedFiltered.slice(scrapRenderLimit, scrapRenderLimit + SCRAP_PAGE_SIZE);
        scrapRenderLimit += nextItems.length;
        container.insertAdjacentHTML('beforeend', nextItems.map(r => _buildScrapItemHtml(r, isGrid)).join(''));
        observeLazyImages(container);
        const sentinel = document.getElementById('scrap-lazy-sentinel');
        if (sentinel) {
            if (scrapRenderLimit >= _scrapSortedFiltered.length) {
                sentinel.remove();
            } else {
                sentinel.innerHTML = `⏳ Chargement progressif (${scrapRenderLimit} / ${_scrapSortedFiltered.length})... <button type="button" class="btn" onclick="showAllScrapItems()" style="margin-left:10px; padding:3px 9px; font-size:11px; background:#334155; color:#e2e8f0; border:none;">Tout afficher</button>`;
            }
        }
    }

    function showAllScrapItems() {
        scrapRenderLimit = _scrapSortedFiltered.length || SCRAP_PAGE_SIZE;
        renderUnscrapedBds();
    }

    async function _inspectSide(path) {
        const res = await fetch(`/api/archive/inspect?path=${encodeURIComponent(path)}`);
        if (!res.ok) return { path, filename: path.split(/[\\/]/).pop(), error: 'Impossible de lire le fichier' };
        return await res.json();
    }

    async function compareTwoLocalFiles(path0, path1) {
        document.getElementById('compare-modal').style.display = 'flex';
        document.getElementById('compare-side-0').innerHTML = '<div class="help-text">Chargement...</div>';
        document.getElementById('compare-side-1').innerHTML = '<div class="help-text">Chargement...</div>';
        const [i0, i1] = await Promise.all([_inspectSide(path0), _inspectSide(path1)]);
        compareSides = [
            { type: 'local', info: i0, page: 0 },
            { type: 'local', info: i1, page: 0 }
        ];
        renderCompareSide(0);
        renderCompareSide(1);
        updateCompareDiffBanner();
    }

    async function compareTelegramWithLocal(msgId) {
        const item = DATA.find(d => d.message_id === msgId);
        if (!item || !item.everything_results || item.everything_results.length === 0) return;
        const localMatch = item.everything_results[0];
        const localPath = localMatch.full_path || (localMatch.path ? (localMatch.path + (localMatch.path.endsWith('\\') ? '' : '\\') + localMatch.filename) : '');
        document.getElementById('compare-modal').style.display = 'flex';
        document.getElementById('compare-side-0').innerHTML = '<div class="help-text">Chargement...</div>';
        document.getElementById('compare-side-1').innerHTML = '<div class="help-text">Chargement...</div>';
        const localInfo = localPath ? await _inspectSide(localPath) : { filename: localMatch.filename, size_mb: ((localMatch.size || 0)/1024/1024).toFixed(2), pages_count: 0 };
        compareSides = [
            {
                type: 'telegram',
                item: item,
                info: {
                    filename: item.filename,
                    path: `Telegram (${item.channel_name || item.channel})`,
                    ext: (item.filename.split('.').pop() || '').toUpperCase(),
                    size_mb: (item.file_size / 1024 / 1024).toFixed(2),
                    pages_count: null,
                    thumb_url: item.thumb_url
                },
                page: 0
            },
            { type: 'local', info: localInfo, page: 0 }
        ];
        renderCompareSide(0);
        renderCompareSide(1);
        updateCompareDiffBanner();
    }

    let compareLargeMode = false;
    let compareLoupeEnabled = false;

    function toggleCompareLoupe() {
        compareLoupeEnabled = !compareLoupeEnabled;
        const btn = document.getElementById('btn-compare-loupe');
        if (btn) {
            btn.innerText = compareLoupeEnabled ? '🔎 Loupe synchro : ON' : '🔎 Loupe synchro : OFF';
            btn.style.background = compareLoupeEnabled ? '#f59e0b' : '#1e293b';
            btn.style.color = compareLoupeEnabled ? '#ffffff' : '#f59e0b';
        }
        if (!compareLoupeEnabled) hideCompareLoupes();
    }

    function updateCompareDiffBanner() {
        const banner = document.getElementById('compare-diff-banner');
        if (!banner) return;
        const p0 = compareSides[0]?.info?.pages_count || 0;
        const p1 = compareSides[1]?.info?.pages_count || 0;
        if (p0 > 0 && p1 > 0 && p0 !== p1) {
            const minP = Math.min(p0, p1);
            const diff = Math.abs(p0 - p1);
            const moreLabel = p0 > p1 ? 'Gauche' : 'Droite';
            banner.style.display = 'flex';
            banner.innerHTML = `
                <span>⚠️ <b>Écart de pagination :</b> ${p0} pages vs ${p1} pages (<b>+${diff} page${diff > 1 ? 's' : ''}</b> côté ${moreLabel})</span>
                <div style="display:flex; gap:6px; flex-wrap:wrap;">
                    <button type="button" class="btn" style="padding:3px 8px; font-size:11px; background:#f59e0b; color:white; border:none;" onclick="jumpToExtraPages(${minP})">📌 Voir les pages en plus (p.${minP + 1})</button>
                    <button type="button" class="btn" style="padding:3px 8px; font-size:11px; background:#334155; color:white; border:none;" onclick="jumpBothToEnd()">🏁 Fin des 2 BD</button>
                </div>`;
        } else {
            banner.style.display = 'none';
        }
    }

    function jumpToExtraPages(startIdx) {
        const p0 = compareSides[0]?.info?.pages_count || 0;
        const p1 = compareSides[1]?.info?.pages_count || 0;
        if (p0 > 0) compareSides[0].page = Math.min(startIdx, p0 - 1);
        if (p1 > 0) compareSides[1].page = Math.min(startIdx, p1 - 1);
        renderCompareSide(0);
        renderCompareSide(1);
    }

    function jumpBothToEnd() {
        const p0 = compareSides[0]?.info?.pages_count || 0;
        const p1 = compareSides[1]?.info?.pages_count || 0;
        if (p0 > 0) compareSides[0].page = p0 - 1;
        if (p1 > 0) compareSides[1].page = p1 - 1;
        renderCompareSide(0);
        renderCompareSide(1);
    }

    function handleCompareLoupeMove(sourceIdx, e) {
        if (!compareLoupeEnabled) return;
        const srcImg = document.getElementById(`cmp-img-${sourceIdx}`);
        if (!srcImg) return;
        const rect = srcImg.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) return;
        const rx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
        const ry = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
        const zoom = 2.8;
        const loupeSize = 170;

        [0, 1].forEach(idx => {
            const img = document.getElementById(`cmp-img-${idx}`);
            const loupe = document.getElementById(`cmp-loupe-${idx}`);
            if (!img || !loupe || !img.complete || !img.naturalWidth) {
                if (loupe) loupe.style.display = 'none';
                return;
            }
            const r = img.getBoundingClientRect();
            const bgW = r.width * zoom;
            const bgH = r.height * zoom;
            const posX = (rx * r.width) - loupeSize / 2;
            const posY = (ry * r.height) - loupeSize / 2;
            const bgPosX = -(rx * bgW - loupeSize / 2);
            const bgPosY = -(ry * bgH - loupeSize / 2);

            loupe.style.display = 'block';
            loupe.style.left = `${img.offsetLeft + posX}px`;
            loupe.style.top = `${img.offsetTop + posY}px`;
            loupe.style.backgroundImage = `url('${img.src}')`;
            loupe.style.backgroundSize = `${bgW}px ${bgH}px`;
            loupe.style.backgroundPosition = `${bgPosX}px ${bgPosY}px`;
        });
    }

    function hideCompareLoupes() {
        [0, 1].forEach(idx => {
            const loupe = document.getElementById(`cmp-loupe-${idx}`);
            if (loupe) loupe.style.display = 'none';
        });
    }

    function toggleCompareLargeMode() {
        compareLargeMode = !compareLargeMode;
        const box = document.getElementById('compare-modal-content');
        const btn = document.getElementById('btn-compare-big');
        if (box) {
            box.style.maxWidth = compareLargeMode ? '98vw' : '1100px';
            box.style.width = compareLargeMode ? '98vw' : '98%';
            box.style.maxHeight = compareLargeMode ? '96vh' : '94vh';
        }
        if (btn) {
            btn.innerText = compareLargeMode ? '🔍 Format normal' : '🔍 Grand format';
            btn.style.background = compareLargeMode ? '#0284c7' : '#1e293b';
            btn.style.color = compareLargeMode ? '#ffffff' : '#38bdf8';
        }
        renderCompareSide(0);
        renderCompareSide(1);
    }

    function setComparePage(sideIdx, pageNum) {
        const side = compareSides[sideIdx];
        if (!side || !side.info || !side.info.pages_count) return;
        const next = Math.max(0, Math.min(side.info.pages_count - 1, pageNum));
        if (next === side.page) return;
        side.page = next;
        renderCompareSide(sideIdx);
    }

    function changeComparePage(sideIdx, delta) {
        const side = compareSides[sideIdx];
        if (!side) return;
        setComparePage(sideIdx, side.page + delta);
    }

    function _removePathFromScrapAndGetNext(removedPath) {
        const remLow = (removedPath || '').toLowerCase();
        const filtered = window._scrapFilteredPaths || [];
        const curIdx = filtered.findIndex(p => (p || '').toLowerCase() === remLow);
        const nextPath = (curIdx !== -1 && curIdx + 1 < filtered.length)
            ? filtered[curIdx + 1]
            : (filtered.find(p => (p || '').toLowerCase() !== remLow) || null);

        lastUnscrapedItems = (lastUnscrapedItems || []).filter(it => (it.full_path || '').toLowerCase() !== remLow);
        for (const p of Array.from(scrapSelectedPaths)) {
            if ((p || '').toLowerCase() === remLow) scrapSelectedPaths.delete(p);
        }
        if (currentView === 'everything') {
            executeLocalSearch();
        } else if (currentView === 'scrap') {
            const sy = window.scrollY;
            renderUnscrapedBds();
            window.scrollTo(0, sy);
        }
        return nextPath
            ? (lastUnscrapedItems.find(it => (it.full_path || '').toLowerCase() === nextPath.toLowerCase()) || null)
            : null;
    }

    async function deleteComparedFile(sideIdx) {
        const side = compareSides[sideIdx];
        if (!side || side.type !== 'local' || !side.info || !side.info.path) return;
        const choice = await customConfirm(`Supprimer définitivement ce fichier doublon ?\n\n<b>${escAttr(side.info.filename)}</b>\n<span style="font-size:12px;color:#94a3b8;">${escAttr(side.info.path)}</span>`);
        if (choice !== 'continue') return;
        const deletedPath = side.info.path;
        const r = await fetch('/api/delete_local_file', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ path: deletedPath })
        });
        const res = await r.json();
        if (res.status === 'ok') {
            showToast('🗑️ Fichier supprimé !', 'success');
            closeModal('compare-modal');
            const nextItem = _removePathFromScrapAndGetNext(deletedPath);
            if (document.getElementById('duplicates-modal').style.display === 'flex') {
                loadLocalDuplicates();
            }
            if (document.getElementById('organize-modal').style.display === 'flex') {
                if (deletedPath.toLowerCase() === (currentOrganizeSource || '').toLowerCase()) {
                    if (currentView === 'scrap' && nextItem) {
                        openOrganizeModal(nextItem.full_path, nextItem.filename);
                    } else {
                        closeModal('organize-modal');
                    }
                } else {
                    checkOrganizeDuplicates();
                }
            }
        } else {
            showToast(`❌ ${res.error || 'Erreur suppression'}`, 'error');
        }
    }

    function renderCompareSide(sideIdx) {
        const el = document.getElementById(`compare-side-${sideIdx}`);
        const side = compareSides[sideIdx];
        if (!el || !side) return;
        const info = side.info || {};
        const other = compareSides[sideIdx === 0 ? 1 : 0];
        const otherSize = other && other.info ? parseFloat(other.info.size_mb || 0) : 0;
        const thisSize = parseFloat(info.size_mb || 0);
        const sizeBadgeColor = (otherSize > 0 && thisSize > otherSize) ? '#22c55e' : '#38bdf8';
        const imgMaxH = compareLargeMode ? '70vh' : '380px';

        let viewerHtml = '';
        const otherPages = other && other.info ? (other.info.pages_count || 0) : 0;
        const isExtraPage = (side.type === 'local' && otherPages > 0 && side.page >= otherPages);

        if (side.type === 'telegram') {
            viewerHtml = info.thumb_url
                ? `<div style="position:relative; background:#020617; border-radius:6px; padding:4px; text-align:center; overflow:hidden;">
                    <img id="cmp-img-${sideIdx}" src="${info.thumb_url}" onmousemove="handleCompareLoupeMove(${sideIdx}, event)" onmouseleave="hideCompareLoupes()" onclick="if(!compareLoupeEnabled) openImagePreview('${escAttr(info.thumb_url)}', '${escAttr(info.filename || '')}')" title="Cliquer pour plein écran (ou activer la loupe synchro)" style="width:100%; max-height:${imgMaxH}; object-fit:contain; border-radius:4px; cursor:${compareLoupeEnabled ? 'crosshair' : 'zoom-in'};">
                    <div id="cmp-loupe-${sideIdx}" style="display:none; position:absolute; width:170px; height:170px; border-radius:50%; border:2px solid #f59e0b; box-shadow:0 8px 24px rgba(0,0,0,0.8); pointer-events:none; background-repeat:no-repeat; z-index:20;"></div>
                   </div>`
                : `<div style="height:240px; display:flex; align-items:center; justify-content:center; color:#64748b;">Pas d'aperçu Telegram</div>`;
        } else if (info.pages_count > 0) {
            const pageUrl = `/api/archive/page?path=${encodeURIComponent(info.path)}&page=${side.page}`;
            viewerHtml = `
                ${isExtraPage ? `<div style="background:#78350f; color:#fde68a; border:1px solid #f59e0b; border-radius:6px; padding:4px 8px; font-size:11px; font-weight:600; text-align:center;">🆕 Page supplémentaire (absente de l'autre BD qui s'arrête à ${otherPages} pages)</div>` : ''}
                <div style="position:relative; background:#020617; border-radius:6px; padding:4px; text-align:center; overflow:hidden;">
                    <img id="cmp-img-${sideIdx}" src="${pageUrl}" onmousemove="handleCompareLoupeMove(${sideIdx}, event)" onmouseleave="hideCompareLoupes()" onclick="if(!compareLoupeEnabled) openImagePreview('${escAttr(pageUrl)}', '${escAttr((info.filename || '') + ' — Page ' + (side.page + 1) + '/' + info.pages_count)}')" title="Cliquer pour afficher cette page en grand (ou activer la loupe synchro)" style="width:100%; max-height:${imgMaxH}; object-fit:contain; border-radius:4px; cursor:${compareLoupeEnabled ? 'crosshair' : 'zoom-in'};">
                    <div id="cmp-loupe-${sideIdx}" style="display:none; position:absolute; width:170px; height:170px; border-radius:50%; border:2px solid #f59e0b; box-shadow:0 8px 24px rgba(0,0,0,0.8); pointer-events:none; background-repeat:no-repeat; z-index:20;"></div>
                </div>
                <div style="display:flex; flex-direction:column; gap:6px;">
                    <input type="range" min="0" max="${info.pages_count - 1}" value="${side.page}" style="width:100%; accent-color:#38bdf8; cursor:pointer;" oninput="const lbl=document.getElementById('cmp-lbl-${sideIdx}'); if(lbl) lbl.innerText='Page '+(parseInt(this.value)+1)+' / ${info.pages_count}';" onchange="setComparePage(${sideIdx}, parseInt(this.value))" title="Glisser pour naviguer rapidement dans la BD">
                    <div style="display:flex; justify-content:center; align-items:center; gap:10px;">
                        <button type="button" class="btn" onclick="changeComparePage(${sideIdx}, -1)" ${side.page <= 0 ? 'disabled' : ''}>◀ Préc.</button>
                        <span id="cmp-lbl-${sideIdx}" style="font-size:12px; color:#cbd5e1; min-width:95px; text-align:center;">Page ${side.page + 1} / ${info.pages_count}</span>
                        <button type="button" class="btn" onclick="changeComparePage(${sideIdx}, 1)" ${side.page >= info.pages_count - 1 ? 'disabled' : ''}>Suiv. ▶</button>
                    </div>
                </div>`;
        } else {
            viewerHtml = `<div style="height:240px; display:flex; align-items:center; justify-content:center; color:#64748b;">Feuilleteur indisponible pour ce format</div>`;
        }

        const actionBtn = side.type === 'local' && info.path
            ? `<button type="button" class="btn" style="background:#ef4444; color:white; border:none;" onclick="deleteComparedFile(${sideIdx})">🗑️ Supprimer celui-ci (garder l'autre)</button>`
            : `<button type="button" class="btn btn-primary" onclick="addDownloadTask(${side.item.message_id}, ${side.item.channel}, '${side.item.filename.replace(/'/g, "\\'")}', false); closeModal('compare-modal'); showToast('📥 Ajouté au panier !', 'success');">📥 Télécharger cette version</button>`;

        el.innerHTML = `
            <div style="font-weight:700; color:#f8fafc; font-size:13px; word-break:break-word;">${side.type === 'telegram' ? '📡 Telegram' : '💾 Disque Local'} — ${escAttr(info.filename || '')}</div>
            <div style="font-size:11px; color:#94a3b8; word-break:break-all;">${escAttr(info.path || '')}</div>
            <div style="display:flex; gap:8px; flex-wrap:wrap; font-size:12px;">
                <span style="background:#1e293b; padding:3px 8px; border-radius:6px; border:1px solid ${sizeBadgeColor}; color:${sizeBadgeColor}; font-weight:700;">⚖️ ${info.size_mb || '?'} Mo</span>
                <span style="background:#1e293b; padding:3px 8px; border-radius:6px; border:1px solid #334155;">📄 ${info.pages_count !== null && info.pages_count !== undefined ? info.pages_count + ' pages' : 'Non téléchargé'}</span>
                <span style="background:#1e293b; padding:3px 8px; border-radius:6px; border:1px solid #334155;">📦 ${escAttr(info.ext || '')}</span>
            </div>
            ${viewerHtml}
            <div style="display:flex; justify-content:flex-end; margin-top:4px;">${actionBtn}</div>`;
    }

    /* === SCRAPPER & CLASSER VERS F:\BD === */
    let currentOrganizeSource = '';
    let orgCurrentPage = 0;
    let orgTotalPages = 0;

    function setOrganizePage(pageIdx) {
        if (!currentOrganizeSource || orgTotalPages <= 0) return;
        const next = Math.max(0, Math.min(orgTotalPages - 1, pageIdx));
        orgCurrentPage = next;
        const coverEl = document.getElementById('org-cover-img');
        if (coverEl) {
            coverEl.style.display = 'block';
            coverEl.src = `/api/archive/page?path=${encodeURIComponent(currentOrganizeSource)}&page=${next}`;
        }
        const slider = document.getElementById('org-page-slider');
        if (slider) slider.value = next;
        const lbl = document.getElementById('org-page-lbl');
        if (lbl) lbl.innerText = `${next + 1}/${orgTotalPages}`;
        const prevBtn = document.getElementById('org-prev-page');
        const nextBtn = document.getElementById('org-next-page');
        if (prevBtn) prevBtn.disabled = next <= 0;
        if (nextBtn) nextBtn.disabled = next >= orgTotalPages - 1;
    }

    async function openOrganizeModal(sourcePath, filename) {
        currentOrganizeSource = sourcePath;
        orgCurrentPage = 0;
        orgTotalPages = 0;
        const pagerWrap = document.getElementById('org-pager-wrap');
        if (pagerWrap) pagerWrap.style.display = 'none';
        document.getElementById('org-source-label').innerText = `Fichier source : ${sourcePath}`;
        document.getElementById('org-scrape-query').value = filename.replace(/\.(cbz|cbr|pdf|epub)$/i, '').replace(/_/g, ' ');
        document.getElementById('org-candidates-wrap').style.display = 'none';
        document.getElementById('org-candidates-wrap').innerHTML = '';
        const dupsBox = document.getElementById('org-dups-box');
        if (dupsBox) { dupsBox.style.display = 'none'; dupsBox.innerHTML = ''; }
        clearTimeout(window._orgDupsTimer);
        ['org-series', 'org-tome', 'org-title', 'org-writer', 'org-penciller', 'org-publisher', 'org-year', 'org-url', 'org-summary'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.value = '';
        });
        const prevEl = document.getElementById('org-preview-path');
        if (prevEl) prevEl.innerText = '';
        window._orgLastReviews = [];
        window._orgReviewIdx = 0;
        const revNav = document.getElementById('org-reviews-nav');
        if (revNav) { revNav.style.display = 'none'; revNav.innerHTML = ''; }
        const coverEl = document.getElementById('org-cover-img');
        if (coverEl) {
            coverEl.style.display = 'block';
            coverEl.src = `/api/local_cover?path=${encodeURIComponent(sourcePath)}`;
        }
        const convWrap = document.getElementById('org-convert-cbz-wrap');
        if (convWrap) convWrap.style.display = /\.(cbr|rar)$/i.test(sourcePath) ? 'flex' : 'none';
        const ciBadge = document.getElementById('org-ci-badge');
        if (ciBadge) ciBadge.style.display = 'none';
        const nextBtn = document.getElementById('org-submit-next-btn');
        if (nextBtn) nextBtn.style.display = (currentView === 'scrap' && (window._scrapFilteredPaths || []).length > 1) ? 'inline-flex' : 'none';
        document.getElementById('organize-modal').style.display = 'flex';

        const subPromise = fetch('/api/library/subfolders').then(r => r.json()).then(lib => {
            const sel = document.getElementById('org-subfolder');
            const subs = lib.subfolders || [''];
            sel.innerHTML = subs.map(s => `<option value="${escAttr(s)}">${s ? s : '(Racine F:\\BD)'}</option>`).join('');
            const defaultSub = subs.find(s => s.toLowerCase() === 'bds2' || s.toLowerCase() === 'bd2');
            if (defaultSub) sel.value = defaultSub;
        }).catch(() => {});

        // Priorité aux métadonnées réelles contenues dans ComicInfo.xml si présentes (CBZ ou CBR)
        let hasCi = false;
        try {
            const [insp] = await Promise.all([
                fetch(`/api/archive/inspect?path=${encodeURIComponent(sourcePath)}`),
                subPromise
            ]);
            if (insp.ok) {
                const info = await insp.json();
                orgTotalPages = info.pages_count || 0;
                if (orgTotalPages > 1) {
                    const pagerWrap = document.getElementById('org-pager-wrap');
                    const slider = document.getElementById('org-page-slider');
                    if (pagerWrap) pagerWrap.style.display = 'flex';
                    if (slider) slider.max = orgTotalPages - 1;
                    setOrganizePage(0);
                }
                const ci = info.comicinfo || {};
                hasCi = !!(ci.series || ci.title || ci.writer || ci.penciller || ci.summary);
                if (hasCi) {
                    document.getElementById('org-series').value = ci.series || '';
                    document.getElementById('org-tome').value = ci.number || '';
                    document.getElementById('org-title').value = ci.title || '';
                    document.getElementById('org-writer').value = ci.writer || '';
                    document.getElementById('org-penciller').value = ci.penciller || '';
                    document.getElementById('org-publisher').value = ci.publisher || '';
                    document.getElementById('org-year').value = ci.year || '';
                    document.getElementById('org-url').value = ci.web || '';
                    document.getElementById('org-summary').value = ci.summary || '';
                    if (ciBadge) {
                        ciBadge.innerText = '📄 Source : ComicInfo.xml interne (déjà présent dans l\'archive)';
                        ciBadge.style.cssText = 'display:block; font-size:12px; color:#4ade80; background:#052e16; padding:6px 10px; border-radius:6px; border:1px solid #22c55e60;';
                    }
                    updateOrganizePreview();
                    return;
                }
            }
        } catch (e) { await subPromise; }

        await runBedethequeScrape();
    }

    async function runBedethequeScrape() {
        const btn = document.getElementById('org-scrape-btn');
        const q = document.getElementById('org-scrape-query').value.trim();
        const filename = currentOrganizeSource.split(/[\\/]/).pop();
        btn.disabled = true;
        btn.innerText = '⏳...';
        try {
            const res = await fetch(`/api/scrape_bedetheque?q=${encodeURIComponent(q)}&filename=${encodeURIComponent(filename)}`);
            const d = await res.json();
            if (d.search_query) {
                document.getElementById('org-scrape-query').value = d.search_query;
            }
            document.getElementById('org-series').value = d.series || '';
            document.getElementById('org-tome').value = (d.tome !== null && d.tome !== undefined) ? d.tome : '';
            document.getElementById('org-title').value = d.title || '';
            document.getElementById('org-writer').value = d.writer || '';
            document.getElementById('org-penciller').value = d.penciller || '';
            document.getElementById('org-publisher').value = d.publisher || '';
            document.getElementById('org-year').value = d.year || '';
            document.getElementById('org-url').value = d.source_url || '';
            document.getElementById('org-summary').value = d.summary || '';

            const scSearchUrl = `https://www.senscritique.com/search?query=${encodeURIComponent(d.search_query || q || d.series || '')}`;
            const isScSource = !!(d.source_url && d.source_url.includes('senscritique.com'));
            const ciBadge = document.getElementById('org-ci-badge');
            if (ciBadge) {
                const src = d.source_name || 'Nom de fichier';
                const srcLink = d.source_url ? ` · <a href="${escAttr(d.source_url)}" target="_blank" style="color:#7dd3fc; text-decoration:underline;">Ouvrir la fiche ↗</a>` : '';
                const scMoreLink = isScSource
                    ? ` · <a href="${escAttr(scSearchUrl)}" target="_blank" style="color:#c4b5fd; text-decoration:underline;">Autres résultats ↗</a>`
                    : '';
                if (src === 'Bedetheque' || src === 'Catalogue BNF' || src === 'SensCritique') {
                    const label = src === 'SensCritique' ? '🎬 Source : SensCritique (résumé + auteurs)' : (src === 'Catalogue BNF' ? '🏛️ Source : Catalogue officiel BNF' : '🌐 Source : Bedetheque');
                    ciBadge.innerHTML = label + srcLink + scMoreLink;
                    ciBadge.style.cssText = 'display:block; font-size:12px; color:#38bdf8; background:#0c4a6e40; padding:6px 10px; border-radius:6px; border:1px solid #38bdf860;';
                } else if (src.includes('OpenLibrary')) {
                    ciBadge.innerHTML = `📚 Source : ${escAttr(src)}` + srcLink;
                    ciBadge.style.cssText = 'display:block; font-size:12px; color:#fbbf24; background:#78350f40; padding:6px 10px; border-radius:6px; border:1px solid #f59e0b60;';
                } else {
                    ciBadge.innerHTML = '📝 Source : Nom de fichier (aucune métadonnée externe trouvée)';
                    ciBadge.style.cssText = 'display:block; font-size:12px; color:#94a3b8; background:#1e293b; padding:6px 10px; border-radius:6px; border:1px solid #475569;';
                }
            }
            const cWrap = document.getElementById('org-candidates-wrap');
            const parts = [];
            if (d.candidates && d.candidates.length > 0) {
                parts.push('<b>Bedetheque :</b> ' + d.candidates.slice(0, 4).map(c =>
                    `<a href="${escAttr(c.url)}" target="_blank" style="color:#38bdf8; margin-right:8px;">${escAttr(c.title)}</a>`
                ).join(''));
            } else if (d.bedetheque_blocked || d.error) {
                const fbInfo = d.source_name ? ` (fallback : <b>${escAttr(d.source_name)}</b>)` : '';
                const bdtLink = d.bedetheque_search_url ? ` · <a href="${escAttr(d.bedetheque_search_url)}" target="_blank" style="color:#38bdf8;">Ouvrir Bedetheque ↗</a>` : '';
                parts.push(`<span style="color:#f59e0b;">⚠️ ${escAttr(d.error || 'Bedetheque inaccessible')}${fbInfo}</span>${bdtLink}`);
            }
            if (parts.length > 0) {
                cWrap.style.display = 'block';
                cWrap.innerHTML = parts.join('<br>');
            } else {
                cWrap.style.display = 'none';
                cWrap.innerHTML = '';
            }

            const revNav = document.getElementById('org-reviews-nav');
            window._orgLastReviews = Array.isArray(d.reviews) ? d.reviews : [];
            window._orgReviewIdx = 0;
            if (revNav) {
                if (!(d.summary || '').trim() && window._orgLastReviews.length > 0) {
                    useReviewAsSummary(0);
                    renderOrganizeReview();
                } else {
                    revNav.style.display = 'none';
                    revNav.innerHTML = '';
                }
            }
            updateOrganizePreview();
        } finally {
            btn.disabled = false;
            btn.innerText = '🌐 Scrapper';
        }
    }

    function renderOrganizeReview() {
        const revNav = document.getElementById('org-reviews-nav');
        const list = window._orgLastReviews || [];
        if (!revNav || list.length === 0) return;
        const idx = Math.max(0, Math.min(window._orgReviewIdx || 0, list.length - 1));
        window._orgReviewIdx = idx;
        const rv = list[idx];
        const meta = [
            rv.author ? escAttr(rv.author) : '',
            rv.rating ? `${rv.rating}/10` : '',
            `👍 ${rv.likes || 0}`
        ].filter(Boolean).join(' · ');
        const linkHtml = rv.url ? `<a href="${escAttr(rv.url)}" target="_blank" style="color:#a78bfa; text-decoration:underline;">↗</a>` : '';
        revNav.style.display = 'flex';
        revNav.innerHTML = `
            <span style="color:#c4b5fd;">💬 ${meta} ${linkHtml}</span>
            <button type="button" class="btn" onclick="stepOrganizeReview(-1)" ${idx <= 0 ? 'disabled' : ''} style="padding:1px 6px; font-size:11px;">◀</button>
            <span style="color:#cbd5e1;">${idx + 1}/${list.length}</span>
            <button type="button" class="btn" onclick="stepOrganizeReview(1)" ${idx >= list.length - 1 ? 'disabled' : ''} style="padding:1px 6px; font-size:11px;">▶</button>`;
    }

    function stepOrganizeReview(delta) {
        const list = window._orgLastReviews || [];
        if (!list.length) return;
        const next = (window._orgReviewIdx || 0) + delta;
        if (next < 0 || next >= list.length) return;
        window._orgReviewIdx = next;
        renderOrganizeReview();
        useReviewAsSummary(next);
    }

    function useReviewAsSummary(idx) {
        const rv = (window._orgLastReviews || [])[idx];
        if (!rv) return;
        const txt = rv.title ? `${rv.title}\n\n${rv.body || ''}` : (rv.body || '');
        document.getElementById('org-summary').value = 'Critique : ' + txt.trim();
    }

    function sanitizeWinName(name) {
        return String(name || '').replace(/[\\/:*?"<>|]+/g, '-').replace(/\s+/g, ' ').replace(/^[ .]+|[ .]+$/g, '');
    }

    function updateOrganizePreview() {
        const series = sanitizeWinName(document.getElementById('org-series').value || 'Divers') || 'Divers';
        const tome = document.getElementById('org-tome').value.trim();
        const title = sanitizeWinName(document.getElementById('org-title').value || '');
        const year = (document.getElementById('org-year').value || '').replace(/\D/g, '').slice(0, 4);
        const sub = document.getElementById('org-subfolder').value;
        const rawExt = (currentOrganizeSource.split('.').pop() || 'cbz').toLowerCase();
        const convertCbz = document.getElementById('org-convert-cbz')?.checked;
        const ext = '.' + ((convertCbz && (rawExt === 'cbr' || rawExt === 'rar')) ? 'cbz' : rawExt);
        let nameHead = series;
        if (tome) nameHead += ` T${tome.padStart(2, '0')}`;
        const titleNoTome = title.replace(/[\s,\-]+(?:tome|vol(?:ume|\.)?|t\.?)\s*\d+\s*$/i, '').trim();
        if (titleNoTome && titleNoTome.toLowerCase() !== series.toLowerCase()) nameHead += ` - ${titleNoTome}`;
        if (year) nameHead += ` (${year})`;
        const root = document.getElementById('library_root')?.value || 'F:\\BD';
        const dest = [root, sub, series, sanitizeWinName(nameHead) + ext].filter(Boolean).join('\\');
        document.getElementById('org-preview-path').innerText = `➡️ ${dest}`;
        clearTimeout(window._orgDupsTimer);
        window._orgDupsTimer = setTimeout(checkOrganizeDuplicates, 450);
    }

    async function checkOrganizeDuplicates() {
        const box = document.getElementById('org-dups-box');
        if (!box || !currentOrganizeSource) return;
        const series = document.getElementById('org-series')?.value.trim() || '';
        const tome = document.getElementById('org-tome')?.value.trim() || '';
        const title = document.getElementById('org-title')?.value.trim() || '';
        if (!series && !title) {
            box.style.display = 'none';
            return;
        }
        try {
            const r = await fetch('/api/check_bd_duplicates', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({
                    source_path: currentOrganizeSource,
                    series: series,
                    tome: tome || null,
                    title: title
                })
            });
            const data = await r.json();
            const matches = data.matches || [];
            if (matches.length === 0) {
                box.style.cssText = 'display:block; background:#052e16; color:#4ade80; border:1px solid #22c55e50; padding:7px 10px; border-radius:6px; font-size:12px;';
                box.innerHTML = '✅ Aucun doublon détecté sur vos disques / Komga.';
                return;
            }
            box.style.cssText = 'display:block; background:#2a1205; color:#fde68a; border:1px solid #f59e0b80; padding:8px 10px; border-radius:6px; font-size:12px;';
            box.innerHTML = `<div style="font-weight:700; margin-bottom:5px;">⚠️ ${matches.length} doublon(s) potentiel(s) trouvé(s) :</div>` + matches.map(m => {
                const mb = m.size ? (m.size / 1024 / 1024).toFixed(1) + ' Mo' : '? Mo';
                const kgTag = m.source === 'Komga' ? `<span style="background:#0284c7;color:white;padding:1px 5px;border-radius:6px;font-size:10px;margin-right:4px;">🔌 Komga${m.pages ? ' ' + m.pages + 'p' : ''}</span>` : '';
                return `<div style="display:flex; justify-content:space-between; align-items:center; gap:8px; padding:4px 0; border-top:1px solid #78350f;">
                    <div style="min-width:0; word-break:break-all;"><b>[${m.score}%]</b> ${kgTag}${escAttr(m.full_path)} <span style="color:#38bdf8;">(${mb})</span></div>
                    <button type="button" class="btn btn-primary" style="padding:2px 7px; font-size:10px; flex-shrink:0;" data-p0="${escAttr(currentOrganizeSource)}" data-p1="${escAttr(m.full_path)}" onclick="compareTwoLocalFiles(this.dataset.p0, this.dataset.p1)">⚖️ Comparer</button>
                </div>`;
            }).join('');
        } catch (e) {
            box.style.display = 'none';
        }
    }

    async function submitOrganizeBD(goNext = false) {
        const btn = document.getElementById('org-submit-btn');
        const nextBtn = document.getElementById('org-submit-next-btn');
        btn.disabled = true;
        if (nextBtn) nextBtn.disabled = true;
        const activeBtn = (goNext && nextBtn) ? nextBtn : btn;
        const origText = activeBtn.innerText;
        activeBtn.innerText = '⏳ Déplacement...';
        try {
            const payload = {
                source_path: currentOrganizeSource,
                subfolder: document.getElementById('org-subfolder').value,
                write_comicinfo: document.getElementById('org-write-ci').checked,
                convert_to_cbz: document.getElementById('org-convert-cbz')?.checked !== false,
                metadata: {
                    series: document.getElementById('org-series').value.trim(),
                    tome: document.getElementById('org-tome').value.trim(),
                    title: document.getElementById('org-title').value.trim(),
                    writer: document.getElementById('org-writer').value.trim(),
                    penciller: document.getElementById('org-penciller').value.trim(),
                    publisher: document.getElementById('org-publisher').value.trim(),
                    year: document.getElementById('org-year').value.trim(),
                    url: document.getElementById('org-url').value.trim(),
                    summary: document.getElementById('org-summary').value.trim()
                }
            };
            const r = await fetch('/api/organize_bd', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify(payload)
            });
            const res = await r.json();
            if (res.status === 'ok') {
                showToast(`✅ Classé dans ${res.target_path}`, 'success');
                const nextItem = _removePathFromScrapAndGetNext(currentOrganizeSource);
                if (goNext && nextItem) {
                    openOrganizeModal(nextItem.full_path, nextItem.filename);
                } else {
                    closeModal('organize-modal');
                }
            } else {
                showToast(`❌ ${res.error || 'Erreur classement'}`, 'error');
            }
        } finally {
            btn.disabled = false;
            if (nextBtn) nextBtn.disabled = false;
            btn.innerText = '📦 Renommer & Déplacer';
            if (nextBtn) nextBtn.innerText = '📦 Déplacer & Suivante ⏭️';
        }
    }
    applyViewParams();
    loadUnscrapedBds();
</script>
</body>
</html>
"""

@app.get("/")
async def get_index():
    try:
        with open(__file__, "r", encoding="utf-8") as f:
            src = f.read()
        start_marker = 'INDEX_HTML = r"""'
        end_marker = '"""\n\n@app.get("/")'
        s_idx = src.find(start_marker)
        e_idx = src.find(end_marker, s_idx)
        if s_idx != -1 and e_idx != -1:
            return HTMLResponse(src[s_idx + len(start_marker):e_idx])
    except Exception:
        pass
    return HTMLResponse(INDEX_HTML)

@app.get("/api/channels_list")
async def get_channels_list():
    config_path = os.path.join(PROJECT_DIR, "config.json")
    if not os.path.exists(config_path):
        return {"channels": [], "active_channel": None, "channel_start_dates": {}}
    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)
    
    channels = config.get("channels", [])
    active_channel = config.get("active_channel", channels[0] if channels else None)
    channel_start_dates = config.get("channel_start_dates", {})
    fallback_start_date = config.get("start_date", "")

    result = []
    dialogs_map = {}
    if telegram_client and telegram_client.is_connected():
        try:
            dialogs = await telegram_client.get_dialogs()
            dialogs_map = {d.entity.id: getattr(d.entity, "title", str(d.entity.id)) for d in dialogs}
        except Exception as e:
            print("Erreur get_dialogs:", e)

    for ch_id in channels:
        name = dialogs_map.get(ch_id)
        if not name:
            try:
                raw_id = int(str(ch_id).replace("-100", ""))
                name = dialogs_map.get(raw_id)
            except Exception:
                pass
        if not name and telegram_client and telegram_client.is_connected():
            try:
                ent = await telegram_client.get_entity(ch_id)
                name = getattr(ent, "title", str(ch_id))
            except Exception:
                name = f"Canal {ch_id}"
        if not name:
            name = f"Canal {ch_id}"
        
        start_d = channel_start_dates.get(str(ch_id), fallback_start_date)
        result.append({
            "id": ch_id,
            "name": name,
            "start_date": start_d,
            "is_active": (ch_id == active_channel)
        })
    
    return {
        "channels": result,
        "active_channel": active_channel,
        "channel_start_dates": channel_start_dates
    }

@app.get("/api/config")
async def get_config():
    config_path = os.path.join(PROJECT_DIR, "config.json")
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

@app.post("/api/config")
async def update_config(request: Request):
    data = await request.json()
    config_path = os.path.join(PROJECT_DIR, "config.json")
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)
        if "start_date" in data:
            config["start_date"] = data.get("start_date", "")
        if "active_channel" in data:
            config["active_channel"] = data.get("active_channel")
        if "channel_start_dates" in data and isinstance(data["channel_start_dates"], dict):
            config["channel_start_dates"] = data["channel_start_dates"]
        if "filter_exclusions_enabled" in data:
            config["filter_exclusions_enabled"] = bool(data["filter_exclusions_enabled"])
        if "exclude_keywords" in data:
            config["exclude_keywords"] = data["exclude_keywords"]
        if "filename_filter" in data:
            config["filename_filter"] = data["filename_filter"]
        if "download_concurrency" in data:
            config["download_concurrency"] = data["download_concurrency"]
        if "max_gallery_size" in data:
            config["max_gallery_size"] = data["max_gallery_size"]
        if "fuzzy_threshold_duplicate" in data:
            config["fuzzy_threshold_duplicate"] = data["fuzzy_threshold_duplicate"]
        if "fuzzy_threshold_review" in data:
            config["fuzzy_threshold_review"] = data["fuzzy_threshold_review"]
        if "channels" in data and isinstance(data["channels"], list):
            config["channels"] = data["channels"]
        if "bd_search_paths" in data and isinstance(data["bd_search_paths"], list):
            config["bd_search_paths"] = data["bd_search_paths"]
        if "komga_enabled" in data:
            config["komga_enabled"] = bool(data["komga_enabled"])
        if "komga_url" in data:
            config["komga_url"] = data["komga_url"]
        if "komga_api_key" in data:
            config["komga_api_key"] = data["komga_api_key"]
        if "komga_username" in data:
            config["komga_username"] = data["komga_username"]
        if "komga_password" in data:
            config["komga_password"] = data["komga_password"]
        if "library_root" in data:
            config["library_root"] = data["library_root"]
        if "groq_api_key" in data:
            config["groq_api_key"] = data["groq_api_key"]
            
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=4, ensure_ascii=False)
    return {"status": "ok"}

@app.post("/api/komga/test")
async def test_komga_api(request: Request):
    data = await request.json()
    from komga_client import test_komga_connection
    return await asyncio.to_thread(test_komga_connection, data)

@app.get("/api/archive/inspect")
async def inspect_archive_api(path: str = ""):
    if not path or not os.path.isfile(path):
        return Response(status_code=404)
    from bd_tools import inspect_archive
    try:
        return await asyncio.to_thread(inspect_archive, os.path.abspath(path))
    except Exception as e:
        return {"error": str(e)}

@app.get("/api/archive/page")
async def get_archive_page_api(path: str = "", page: int = 0):
    if not path or not os.path.isfile(path):
        return Response(status_code=404)
    from bd_tools import extract_archive_page, guess_image_mime
    try:
        data = await asyncio.to_thread(extract_archive_page, os.path.abspath(path), page)
        if not data:
            return Response(status_code=404)
        return Response(content=data, media_type=guess_image_mime(data), headers={"Cache-Control": "public, max-age=3600"})
    except Exception:
        return Response(status_code=404)

EROTIC_BDS_FILE = os.path.join(PROJECT_DIR, "erotic_bds.json")
_EROTIC_AUTO_RE = re.compile(
    r"(?:^|[\\/_.\-\s\[\(])(erotique|érotique|erotiques|érotiques|xxx|hentai|nsfw|18\+|\+18|bd[\s._-]*x)(?:$|[\\/_.\-\s\]\)])",
    re.IGNORECASE,
)


def _load_erotic_state():
    if not os.path.exists(EROTIC_BDS_FILE):
        return set(), set()
    try:
        with open(EROTIC_BDS_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        return set(p.lower() for p in d.get("marked", [])), set(p.lower() for p in d.get("unmarked", []))
    except Exception:
        return set(), set()


def _save_erotic_state(marked: set, unmarked: set):
    with open(EROTIC_BDS_FILE, "w", encoding="utf-8") as f:
        json.dump({"marked": sorted(marked), "unmarked": sorted(unmarked)}, f, ensure_ascii=False, indent=2)


@app.get("/api/unscraped_bds")
async def get_unscraped_bds_api(q: str = ""):
    config_path = os.path.join(PROJECT_DIR, "config.json")
    config = {}
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)
    everything_url = config.get("everything_api_url", "http://localhost:8070")
    search_paths = config.get("bd_search_paths", [])
    library_root = config.get("library_root", r"F:\BD")
    from bd_tools import find_unscraped_bds
    try:
        items = await asyncio.to_thread(find_unscraped_bds, everything_url, search_paths, library_root, q)
        marked, unmarked = _load_erotic_state()
        for it in items:
            fp_low = (it.get("full_path") or "").lower()
            if fp_low in marked:
                it["erotic"] = True
            elif fp_low in unmarked:
                it["erotic"] = False
            else:
                it["erotic"] = bool(_EROTIC_AUTO_RE.search(it.get("full_path") or ""))
        return {"items": items, "total": len(items)}
    except Exception as e:
        return {"items": [], "total": 0, "error": str(e)}


@app.post("/api/scrap/toggle_erotic")
async def toggle_scrap_erotic_api(request: Request):
    data = await request.json()
    paths = [p.strip() for p in (data.get("paths") or []) if p and isinstance(p, str)]
    erotic = bool(data.get("erotic", True))
    marked, unmarked = _load_erotic_state()
    for p in paths:
        p_low = p.lower()
        if erotic:
            marked.add(p_low)
            unmarked.discard(p_low)
        else:
            marked.discard(p_low)
            unmarked.add(p_low)
    _save_erotic_state(marked, unmarked)
    return {"status": "ok", "count": len(paths), "erotic": erotic}


_erotic_state_lock = threading.Lock()


@app.post("/api/scrap/convert_cbz")
async def convert_scrap_cbz_api(request: Request):
    data = await request.json()
    paths = [os.path.abspath(p) for p in (data.get("paths") or []) if p and isinstance(p, str)]
    config_path = os.path.join(PROJECT_DIR, "config.json")
    allowed_roots = [os.path.abspath(PROJECT_DIR)]
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            c = json.load(f)
        for p in c.get("bd_search_paths", []) + ([c.get("download_path")] if c.get("download_path") else []) + ([c.get("library_root")] if c.get("library_root") else []):
            if p:
                allowed_roots.append(os.path.abspath(p))

    from bd_tools import convert_cbr_to_cbz_inplace

    def _run_batch():
        converted = []
        skipped = []
        errors = []
        for target in paths:
            if not any(target.lower().startswith(r.lower()) for r in allowed_roots):
                errors.append({"path": target, "error": "Chemin hors des dossiers BD autorisés"})
                continue
            try:
                res = convert_cbr_to_cbz_inplace(target)
                if res.get("status") == "ok":
                    converted.append(res)
                else:
                    skipped.append(target)
            except Exception as ex:
                errors.append({"path": target, "error": str(ex)})
        if converted:
            with _erotic_state_lock:
                marked, unmarked = _load_erotic_state()
                erotic_changed = False
                for res in converted:
                    old_low = res["old_path"].lower()
                    new_low = res["new_path"].lower()
                    if old_low in marked:
                        marked.discard(old_low)
                        marked.add(new_low)
                        erotic_changed = True
                    if old_low in unmarked:
                        unmarked.discard(old_low)
                        unmarked.add(new_low)
                        erotic_changed = True
                if erotic_changed:
                    _save_erotic_state(marked, unmarked)
        return {"status": "ok", "converted": converted, "skipped": skipped, "errors": errors}

    return await asyncio.to_thread(_run_batch)

@app.get("/api/local_duplicates")
async def get_local_duplicates_api(q: str = ""):
    config_path = os.path.join(PROJECT_DIR, "config.json")
    config = {}
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)
    everything_url = config.get("everything_api_url", "http://localhost:8070")
    search_paths = config.get("bd_search_paths", [])
    from bd_tools import find_local_duplicates
    try:
        groups = await asyncio.to_thread(find_local_duplicates, everything_url, search_paths, q, config)
        return {"groups": groups}
    except Exception as e:
        return {"groups": [], "error": str(e)}

@app.post("/api/delete_local_file")
async def delete_local_file_api(request: Request):
    data = await request.json()
    target = os.path.abspath(data.get("path", ""))
    if not target or not os.path.isfile(target):
        return {"status": "error", "error": "Fichier introuvable"}
    config_path = os.path.join(PROJECT_DIR, "config.json")
    allowed_roots = [os.path.abspath(PROJECT_DIR)]
    lib_root = os.path.abspath(r"F:\BD")
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            c = json.load(f)
        if c.get("library_root"):
            lib_root = os.path.abspath(c["library_root"])
        for p in c.get("bd_search_paths", []) + ([c.get("download_path")] if c.get("download_path") else []) + ([c.get("library_root")] if c.get("library_root") else []):
            if p:
                allowed_roots.append(os.path.abspath(p))
    if not any(target.lower().startswith(r.lower()) for r in allowed_roots):
        return {"status": "error", "error": "Chemin hors des dossiers BD autorisés"}
    try:
        os.remove(target)
        removed_dirs = []
        cleanup_prefixes = [
            r.lower().rstrip("\\/") + os.sep
            for r in (lib_root, os.path.abspath(r"F:\BD Topectra"))
        ]
        parent = os.path.dirname(target)
        while parent and any(parent.lower().startswith(p) for p in cleanup_prefixes):
            if os.path.isdir(parent) and not os.listdir(parent):
                os.rmdir(parent)
                removed_dirs.append(parent)
                parent = os.path.dirname(parent)
            else:
                break
        if c.get("komga_enabled"):
            from komga_client import rescan_komga_for_path
            asyncio.create_task(asyncio.to_thread(rescan_komga_for_path, target, c))
        return {"status": "ok", "removed_dirs": removed_dirs}
    except Exception as e:
        return {"status": "error", "error": str(e)}

@app.get("/api/library/subfolders")
async def get_library_subfolders_api():
    config_path = os.path.join(PROJECT_DIR, "config.json")
    lib_root = r"F:\BD"
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            c = json.load(f)
        if c.get("library_root"):
            lib_root = c["library_root"]
    subfolders = [""]
    if os.path.isdir(lib_root):
        try:
            for d in sorted(os.listdir(lib_root)):
                if os.path.isdir(os.path.join(lib_root, d)) and not d.startswith("."):
                    subfolders.append(d)
        except Exception:
            pass
    return {"library_root": lib_root, "subfolders": subfolders}

@app.get("/api/scrape_bedetheque")
async def scrape_bedetheque_api(q: str = "", filename: str = ""):
    config_path = os.path.join(PROJECT_DIR, "config.json")
    config = {}
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                config = json.load(f)
        except Exception:
            pass
    from bd_tools import scrape_bedetheque
    return await asyncio.to_thread(scrape_bedetheque, q, filename, config)

@app.post("/api/check_bd_duplicates")
async def check_bd_duplicates_api(request: Request):
    data = await request.json()
    config_path = os.path.join(PROJECT_DIR, "config.json")
    config = {}
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                config = json.load(f)
        except Exception:
            pass
    everything_url = config.get("everything_api_url", "http://localhost:8070")
    search_paths = config.get("bd_search_paths", [])
    from bd_tools import check_bd_duplicates_by_meta
    matches = await asyncio.to_thread(
        check_bd_duplicates_by_meta,
        data.get("source_path", ""),
        data.get("series", ""),
        data.get("tome"),
        data.get("title", ""),
        everything_url,
        search_paths,
        config,
    )
    return {"matches": matches}

@app.post("/api/organize_bd")
async def organize_bd_api(request: Request):
    data = await request.json()
    config_path = os.path.join(PROJECT_DIR, "config.json")
    lib_root = r"F:\BD"
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            c = json.load(f)
        if c.get("library_root"):
            lib_root = c["library_root"]
    from bd_tools import organize_bd_to_library
    try:
        res = await asyncio.to_thread(
            organize_bd_to_library,
            data.get("source_path", ""),
            data.get("dest_root") or lib_root,
            data.get("subfolder", ""),
            data.get("metadata", {}),
            bool(data.get("write_comicinfo", True)),
            data.get("custom_filename", ""),
            bool(data.get("convert_to_cbz", True)),
        )
        return res
    except Exception as e:
        return {"status": "error", "error": str(e)}

@app.post("/api/save_selection")
async def save_selection(request: Request):
    data = await request.json()
    selection_path = os.path.join(PROJECT_DIR, "selection.json")
    with open(selection_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
    return {"status": "ok"}

QUEUE_FILE = os.path.join(PROJECT_DIR, "downloads_queue.json")

def load_persistent_queue():
    if os.path.exists(QUEUE_FILE):
        try:
            with open(QUEUE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []

def save_persistent_queue(items):
    try:
        with open(QUEUE_FILE, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=4, ensure_ascii=False)
    except Exception:
        pass

def remove_from_persistent_queue(msg_id):
    try:
        items = load_persistent_queue()
        filtered = [it for it in items if int(it.get("message_id", 0)) != int(msg_id)]
        if len(filtered) != len(items):
            save_persistent_queue(filtered)
    except Exception:
        pass

@app.get("/api/queue")
async def get_queue_api():
    return {
        "queue": load_persistent_queue(),
        "active_ids": [int(k) for k in active_download_tasks.keys() if not active_download_tasks[k].done()]
    }

@app.post("/api/queue")
async def save_queue_api(request: Request):
    data = await request.json()
    items = data.get("queue", [])
    save_persistent_queue(items)
    return {"status": "ok", "count": len(items)}

@app.delete("/api/queue")
async def clear_queue_api():
    save_persistent_queue([])
    return {"status": "ok"}

@app.get("/api/everything")
async def manual_everything_search(q: str = "", original: str = ""):
    config_path = os.path.join(PROJECT_DIR, "config.json")
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)
    else:
        config = {}
        
    everything_url = config.get("everything_api_url", "http://localhost:8070")
    search_paths = config.get("bd_search_paths", [])
    
    import urllib.parse
    import urllib.request
    from fuzzy_matcher import fuzzy_score, get_search_keywords
    
    ext_filter = "ext:cbz;cbr;pdf;epub;rar;zip"
    path_filter = ""
    if search_paths:
        path_parts = " | ".join(f'<"{p}">' for p in search_paths)
        path_filter = f"<{path_parts}> "
        
    def query_everything(search_str, count=50):
        if not search_str or not search_str.strip():
            return []
        try:
            full_q = f"{path_filter}{search_str} {ext_filter}".strip()
            # Everything HTTP API utilise le paramètre 's'
            url = f"{everything_url}/?s={urllib.parse.quote(full_q)}&json=1&count={count}&path_column=1&size_column=1"
            req = urllib.request.urlopen(url, timeout=6)
            data = json.loads(req.read().decode('utf-8', errors='replace'))
            return data.get('results', [])
        except Exception:
            try:
                # Fallback éventuel sur le paramètre 'search'
                url = f"{everything_url}/?search={urllib.parse.quote(full_q)}&json=1&count={count}&path_column=1&size_column=1"
                req = urllib.request.urlopen(url, timeout=6)
                data = json.loads(req.read().decode('utf-8', errors='replace'))
                return data.get('results', [])
            except Exception:
                return []

    # Nettoyage de q : retirer les caractères qui polluent la syntaxe Everything (les tirets '-' qui provoquent une exclusion, parenthèses, crochets, etc.)
    clean_q = re.sub(r'[\-_.\s\[\]\(\)\{\}\!\@\#\$\%\^\&\*\"\'\:\;\,]+', ' ', q).strip()
    words = [w for w in clean_q.split() if len(w) >= 2]
    
    results = []
    
    # Étape 1 : Recherche par mots nettoyés
    if words:
        if len(words) <= 3:
            results = query_everything(" ".join(words))
        else:
            # Si beaucoup de mots (titre long avec sous-titre, numéro, etc.), chercher d'abord avec les 3 premiers
            results = query_everything(" ".join(words[:3]))
            if not results:
                results = query_everything(" ".join(words[:2]))

    # Étape 2 : Si aucun résultat, fallback sur les mots-clés extraits (comme lors du scan automatique)
    if not results:
        target_name = original or q
        kw = get_search_keywords(target_name, max_keywords=3)
        if kw:
            results = query_everything(" ".join(kw))
            
    # Étape 3 : Si toujours rien, fallback sur les 2 premiers mots-clés
    if not results and (original or q):
        target_name = original or q
        kw = get_search_keywords(target_name, max_keywords=2)
        if kw:
            results = query_everything(" ".join(kw))
            
    # Calcul du fuzzy score pour chaque résultat
    target_to_score = original if original else q
    scored = []
    seen = set()
    for r in results:
        name = r.get('name', '')
        path = r.get('path', '')
        full_key = os.path.join(path, name)
        if full_key in seen:
            continue
        seen.add(full_key)
        
        size = r.get('size', '0')
        try:
            size_int = int(size)
        except Exception:
            size_int = 0
            
        score = fuzzy_score(target_to_score, name)
        scored.append({
            'filename': name,
            'path': path,
            'size': size_int,
            'score': score
        })
        
    scored.sort(key=lambda x: x['score'], reverse=True)
    return scored[:30]


_LOCAL_COVER_IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")

def _natural_sort_key(text: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', text)]

def _find_7z_exe():
    found = shutil.which("7z")
    if found:
        return found
    for candidate in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"):
        if os.path.isfile(candidate):
            return candidate
    return None

def _guess_image_mime(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return "image/jpeg"

def _is_valid_archive_image(name: str) -> bool:
    if not name or name.endswith(("/", "\\")):
        return False
    norm = name.replace("\\", "/")
    if "__MACOSX/" in norm:
        return False
    base = norm.rsplit("/", 1)[-1]
    if base.startswith(".") or base.lower() == "thumbs.db":
        return False
    return os.path.splitext(base)[1].lower() in _LOCAL_COVER_IMG_EXTS

_cover_7z_semaphore = threading.Semaphore(2)


def _extract_with_7z(seven_zip: str, abs_path: str):
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    with _cover_7z_semaphore:
        proc = subprocess.run(
            [seven_zip, "l", "-slt", "-sccUTF-8", abs_path],
            capture_output=True,
            timeout=15,
            creationflags=flags,
        )
        if proc.returncode != 0:
            return None
        listing = proc.stdout.decode("utf-8", errors="replace")
        sep_idx = listing.find("----------")
        if sep_idx == -1:
            return None
        entries = []
        for line in listing[sep_idx:].splitlines():
            if line.startswith("Path = "):
                entry = line[7:].strip()
                if _is_valid_archive_image(entry):
                    entries.append(entry)
        if not entries:
            return None
        entries.sort(key=_natural_sort_key)
        ext_proc = subprocess.run(
            [seven_zip, "e", "-so", "-sccUTF-8", abs_path, entries[0]],
            capture_output=True,
            timeout=15,
            creationflags=flags,
        )
        if ext_proc.returncode != 0 or not ext_proc.stdout:
            return None
        return ext_proc.stdout

def _extract_local_cover_sync(abs_path: str, cache_file: str):
    if os.path.isfile(cache_file):
        with open(cache_file, "rb") as f:
            return f.read()

    ext = os.path.splitext(abs_path)[1].lower()
    data = None

    if ext in (".cbz", ".zip"):
        try:
            with zipfile.ZipFile(abs_path, "r") as zf:
                imgs = [n for n in zf.namelist() if _is_valid_archive_image(n)]
                if imgs:
                    imgs.sort(key=_natural_sort_key)
                    data = zf.read(imgs[0])
        except zipfile.BadZipFile:
            # Certaines archives .cbz sont en réalité des RAR renommés
            seven_zip = _find_7z_exe()
            if seven_zip:
                data = _extract_with_7z(seven_zip, abs_path)
    elif ext in (".cbr", ".rar"):
        seven_zip = _find_7z_exe()
        if seven_zip:
            data = _extract_with_7z(seven_zip, abs_path)

    if data:
        os.makedirs(os.path.dirname(cache_file), exist_ok=True)
        with open(cache_file, "wb") as f:
            f.write(data)
    return data

def _make_cover_thumb_sync(abs_path: str, cache_file: str, thumb_file: str):
    if os.path.isfile(thumb_file):
        with open(thumb_file, "rb") as f:
            return f.read(), "image/jpeg"
    data = _extract_local_cover_sync(abs_path, cache_file)
    if not data:
        return None, None
    try:
        import io
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            elif im.mode == "L":
                im = im.convert("RGB")
            im.thumbnail((400, 600), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=82, optimize=True)
            thumb_bytes = buf.getvalue()
        os.makedirs(os.path.dirname(thumb_file), exist_ok=True)
        with open(thumb_file, "wb") as f:
            f.write(thumb_bytes)
        return thumb_bytes, "image/jpeg"
    except Exception:
        return data, _guess_image_mime(data)


@app.get("/api/local_cover")
async def get_local_cover(path: str = "", thumb: int = 0):
    if not path:
        return Response(status_code=400)

    abs_path = os.path.abspath(path)
    if not os.path.isfile(abs_path):
        return Response(status_code=404)

    ext = os.path.splitext(abs_path)[1].lower()
    if ext not in (".cbz", ".zip", ".cbr", ".rar"):
        return Response(status_code=404)

    config_path = os.path.join(PROJECT_DIR, "config.json")
    search_paths = []
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                search_paths = json.load(f).get("bd_search_paths", [])
        except Exception:
            search_paths = []

    if search_paths:
        norm_target = os.path.normcase(abs_path)
        allowed = False
        for base in search_paths:
            norm_base = os.path.normcase(os.path.abspath(base))
            try:
                if os.path.commonpath([norm_target, norm_base]) == norm_base:
                    allowed = True
                    break
            except ValueError:
                continue
        if not allowed:
            return Response(status_code=403)

    stat = os.stat(abs_path)
    key_raw = f"{os.path.normcase(abs_path)}|{stat.st_mtime_ns}|{stat.st_size}"
    cache_hash = hashlib.md5(key_raw.encode("utf-8")).hexdigest()
    cache_dir = os.path.join(PROJECT_DIR, "thumbs", "local_cache")
    cache_file = os.path.join(cache_dir, f"{cache_hash}.bin")

    if thumb:
        thumb_file = os.path.join(cache_dir, f"{cache_hash}_t400.jpg")
        try:
            data, mime = await asyncio.to_thread(_make_cover_thumb_sync, abs_path, cache_file, thumb_file)
        except Exception:
            return Response(status_code=404)
        if not data:
            return Response(status_code=404)
        return Response(
            content=data,
            media_type=mime,
            headers={"Cache-Control": "public, max-age=86400"},
        )

    try:
        data = await asyncio.to_thread(_extract_local_cover_sync, abs_path, cache_file)
    except Exception:
        return Response(status_code=404)

    if not data:
        return Response(status_code=404)

    return Response(
        content=data,
        media_type=_guess_image_mime(data),
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/gallery")

async def serve_gallery():
    gallery_path = os.path.join(PROJECT_DIR, "gallery.html")
    if not os.path.exists(gallery_path):
        return HTMLResponse("<h1>Galerie non générée</h1><p>Cliquez d'abord sur 'Générer la Galerie' dans le panneau principal.</p><a href='/'>Retour</a>", status_code=404)
    
    with open(gallery_path, "r", encoding="utf-8") as f:
        html = f.read()
    
    # Injection du script pour intercepter le bouton Enregistrer
    injection = """
<script>
// Override pour Web UI : on POST les données et on redirige pour lancer le téléchargement
exportSelection = function() {
  const markRead = document.getElementById('mark-read').checked;
  const files = DATA.filter(d=>selected.has(d.message_id))
    .map(d=>({channel:d.channel,message_id:d.message_id,filename:d.filename}));
  const payload = { mark_read:markRead, scan_boundary:SCAN_BOUNDARY, files:files };
  fetch('/api/save_selection', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload)
  }).then(r => {
    window.location.href = '/?action=download';
  });
}
</script>
</body>
"""
    html = html.replace("</body>", injection)
    return HTMLResponse(html)

from fastapi.responses import FileResponse
from fastapi import HTTPException
import unicodedata

def normalize_for_matching_py(text: str) -> str:
    if not text:
        return ""
    text = unicodedata.normalize('NFKD', text)
    text = ''.join(c for c in text if not unicodedata.combining(c))
    text = text.lower()
    text = re.sub(r'[\-_.\s\[\]\(\)\{\}\+]+', ' ', text)
    return text.strip()

def matches_exclusion_py(keyword: str, filename: str) -> bool:
    k = normalize_for_matching_py(keyword)
    if not k:
        return False
    return k in normalize_for_matching_py(filename)

thumb_semaphore = None

async def download_thumb_task(client, photo, path):
    global thumb_semaphore
    if thumb_semaphore is None:
        thumb_semaphore = asyncio.Semaphore(4)
        
    try:
        if not os.path.exists(path):
            tmp_path = path + ".tmp"
            async with thumb_semaphore:
                await client.download_media(photo, file=tmp_path)
            if os.path.exists(tmp_path):
                os.replace(tmp_path, path)
    except Exception as e:
        print("Erreur download thumb:", e)

@app.get("/api/wait_thumb/{message_id}")
async def wait_thumb(message_id: int):
    thumb_path = os.path.join(PROJECT_DIR, "thumbs", f"{message_id}.jpg")
    for _ in range(60): # 30 seconds max
        if os.path.exists(thumb_path):
            return FileResponse(thumb_path)
        await asyncio.sleep(0.5)
    raise HTTPException(status_code=404, detail="Thumbnail timeout")

@app.websocket("/api/scan_stream")
async def scan_stream(websocket: WebSocket, continue_date: str = None, search_query: str = None, skip: int = 0, channel_id: int = None):
    await websocket.accept()
    if not telegram_client:
        await websocket.send_json({"type": "error", "message": "Telegram client non connecté (vérifiez api_id/hash dans config.json)."})
        await websocket.close()
        return

    # Load config
    config_path = os.path.join(PROJECT_DIR, "config.json")
    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)
        
    all_channels = config.get("channels", [])
    active_channel = config.get("active_channel", all_channels[0] if all_channels else None)
    channel_start_dates = config.get("channel_start_dates", {})
    
    if channel_id:
        target_channels = [channel_id]
    elif active_channel:
        target_channels = [active_channel]
    else:
        target_channels = all_channels

    everything_url = config.get("everything_api_url", "http://localhost:8070")
    threshold_dup = config.get("fuzzy_threshold_duplicate", 85)
    threshold_rev = config.get("fuzzy_threshold_review", 50)
    filename_filter = config.get("filename_filter", [])
    exclude_keywords = config.get("exclude_keywords", [])
    filter_exclusions_enabled = config.get("filter_exclusions_enabled", True)
    search_paths = config.get("bd_search_paths", [])
    
    # Limite du nombre de cartes a afficher
    max_cards = config.get("max_gallery_size", config.get("max_downloads_per_run", 50))
    if max_cards == 0:
        max_cards = 9999

    from telegram_scraper import SUPPORTED_EXTENSIONS, _extract_filename_and_ext
    from everything_checker import search_by_keywords
    from fuzzy_matcher import rank_matches
    from datetime import datetime, timezone, timedelta

    try:
        dialogs = await telegram_client.get_dialogs()
        dialog_by_id = {d.entity.id: d for d in dialogs}
        
        total_found = 0
        total_scanned = 0
        total_excluded = 0
        active_exclusions_triggered = {}
        global_last_date = None
        
        for channel in target_channels:
            if total_found >= max_cards:
                break
                
            entity = await telegram_client.get_entity(channel)
            channel_name = getattr(entity, "title", str(channel))
            entity_id = entity.id
            
            dialog = dialog_by_id.get(entity_id)
            read_max_id = dialog.dialog.read_inbox_max_id if dialog else 0
            
            await websocket.send_json({"type": "info", "message": f"Scan du channel : {channel_name}..."})
            
            # Calculer la date de départ pour ce canal spécifique
            ch_start_str = channel_start_dates.get(str(channel), config.get("start_date", ""))
            start_date_dt = None
            if ch_start_str:
                try:
                    start_date_dt = datetime.fromisoformat(ch_start_str)
                    if start_date_dt.tzinfo is None:
                        start_date_dt = start_date_dt.replace(tzinfo=timezone.utc)
                except Exception:
                    try:
                        start_date_dt = datetime.strptime(ch_start_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                    except Exception:
                        pass

            skipped_so_far = 0
            if search_query:
                kwargs = {'search': search_query, 'limit': None}
            else:
                kwargs = {'reverse': True}
                if continue_date:
                    kwargs["offset_date"] = datetime.fromisoformat(continue_date) - timedelta(seconds=2)
                elif start_date_dt:
                    kwargs['offset_date'] = start_date_dt
                else:
                    kwargs['min_id'] = read_max_id
                
            last_photo = None
            
            async for message in telegram_client.iter_messages(entity, **kwargs):
                if message.date:
                    global_last_date = message.date.isoformat()
                if total_found >= max_cards:
                    await websocket.send_json({"type": "info", "message": f"Limite globale de {max_cards} BD atteinte."})
                    break
                
                total_scanned += 1
                if total_scanned % 100 == 0:
                    await websocket.send_json({"type": "info", "message": f"Scan {channel_name} : {total_scanned} messages analysés..."})
                    
                if message.photo:
                    if not search_query:
                        last_photo = message
                    continue
                    
                if message.document:
                    if search_query and skipped_so_far < skip:
                        skipped_so_far += 1
                        continue
                        
                    filename, ext = _extract_filename_and_ext(message)
                    
                    cover = None
                    if not search_query and last_photo is not None:
                        same_group = (message.grouped_id and message.grouped_id == getattr(last_photo, 'grouped_id', None))
                        if same_group or (1 <= message.id - last_photo.id <= 2):
                            cover = last_photo
                    
                    if cover is None:
                        try:
                            # Rechercher la pochette parmi les messages adjacents
                            # Ordre de priorité : id-1 (juste avant), id-2, id+1, id-3, id+2
                            check_ids = [message.id - 1, message.id - 2, message.id + 1, message.id - 3, message.id + 2]
                            nearby_msgs = await telegram_client.get_messages(entity, ids=check_ids)
                            if nearby_msgs:
                                if not isinstance(nearby_msgs, list):
                                    nearby_msgs = [nearby_msgs]
                                # 1. Priorité au même group_id (album Telegram)
                                if message.grouped_id:
                                    for c_msg in nearby_msgs:
                                        if c_msg and getattr(c_msg, 'photo', None) and getattr(c_msg, 'grouped_id', None) == message.grouped_id:
                                            cover = c_msg
                                            break
                                # 2. Sinon priorité par ordre chronologique naturel (id-1, id-2, id+1...)
                                if cover is None:
                                    for c_msg in nearby_msgs:
                                        if c_msg and getattr(c_msg, 'photo', None):
                                            cover = c_msg
                                            break
                        except Exception:
                            pass
                                    
                    last_photo = None
                    
                    if ext not in SUPPORTED_EXTENSIONS:
                        continue
                    if filename_filter:
                        if not any(t.lower() in filename.lower() for t in filename_filter):
                            continue
                    
                    # Vérification des séries et mots-clés exclus (avec normalisation)
                    is_excluded = False
                    matched_kw = None
                    if exclude_keywords:
                        for k in exclude_keywords:
                            if matches_exclusion_py(k, filename):
                                is_excluded = True
                                matched_kw = k
                                break
                    
                    if is_excluded:
                        total_excluded += 1
                        active_exclusions_triggered[matched_kw] = active_exclusions_triggered.get(matched_kw, 0) + 1
                        if filter_exclusions_enabled:
                            continue
                            
                    # Everything search + Komga metadata matching
                    ev_results = search_by_keywords(filename, search_paths, api_url=everything_url)
                    ranked = rank_matches(filename, ev_results)
                    if config.get("komga_enabled"):
                        from komga_client import search_komga_matches
                        komga_ranked = await asyncio.to_thread(search_komga_matches, filename, config)
                        if komga_ranked:
                            by_path = {m.get("full_path", "").lower(): m for m in ranked if m.get("full_path")}
                            for km in komga_ranked:
                                kp = km.get("full_path", "").lower()
                                if kp and kp in by_path:
                                    existing = by_path[kp]
                                    existing["score"] = max(existing.get("score", 0), km.get("score", 0))
                                    existing["source"] = "Komga"
                                    for field in ("pages", "komga_series", "komga_title", "komga_number", "komga_authors"):
                                        if km.get(field):
                                            existing[field] = km[field]
                                    if not existing.get("size") and km.get("size"):
                                        existing["size"] = km["size"]
                                else:
                                    ranked.append(km)
                            ranked.sort(key=lambda x: x["score"], reverse=True)
                    
                    best_match = ranked[0] if ranked else None
                    score = best_match['score'] if best_match else 0
                    
                    status = "NOUVEAU"
                    if score >= threshold_dup:
                        status = "DOUBLON"
                    elif score >= threshold_rev:
                        status = "INCERTAIN"
                        
                    # Optimisation chargement : Ne pas télécharger de miniature depuis Telegram pour les doublons ou BD exclues
                    thumb_url = None
                    if cover and status != "DOUBLON" and not is_excluded:
                        thumb_dir = os.path.join(PROJECT_DIR, "thumbs")
                        os.makedirs(thumb_dir, exist_ok=True)
                        thumb_path = os.path.join(thumb_dir, f"{message.id}.jpg")
                        if not os.path.exists(thumb_path):
                            asyncio.create_task(download_thumb_task(telegram_client, cover.photo, thumb_path))
                            thumb_url = f"/api/wait_thumb/{message.id}"
                        else:
                            thumb_url = f"/thumbs/{message.id}.jpg"
                    elif cover and status == "DOUBLON":
                        # Réutiliser la miniature locale si elle a déjà été téléchargée précédemment
                        thumb_path = os.path.join(PROJECT_DIR, "thumbs", f"{message.id}.jpg")
                        if os.path.exists(thumb_path):
                            thumb_url = f"/thumbs/{message.id}.jpg"
                        
                    data = {
                        "type": "comic",
                        "channel": channel,
                        "channel_name": channel_name,
                        "message_id": message.id,
                        "filename": filename,
                        "file_size": message.document.size,
                        "date": message.date.strftime("%Y-%m-%d %H:%M"),
                        "thumb_url": thumb_url,
                        "status": status,
                        "score": score,
                        "everything_results": ranked[:5],
                        "is_excluded": is_excluded,
                        "matched_exclusion": matched_kw
                    }
                    await websocket.send_json(data)
                    total_found += 1
                    
        # Sauvegarde de la progression par canal
        if global_last_date and target_channels and not search_query:
            scanned_ch = target_channels[0]
            if "channel_start_dates" not in config:
                config["channel_start_dates"] = {}
            config["channel_start_dates"][str(scanned_ch)] = global_last_date
            if scanned_ch == active_channel:
                config["start_date"] = global_last_date
            with open(config_path, "w", encoding="utf-8") as f:
                json.dump(config, f, indent=4, ensure_ascii=False)

        done_msg = f"Terminé ! {total_found} BD trouvées parmi {total_scanned} messages scannés"
        if total_excluded > 0:
            if filter_exclusions_enabled:
                done_msg += f" ({total_excluded} BD exclues masquées)."
            else:
                done_msg += f" ({total_excluded} BD détectées dans la liste des exclusions)."
        else:
            done_msg += "."

        await websocket.send_json({
            "type": "done",
            "message": done_msg,
            "total_found": total_found,
            "last_date": global_last_date,
            "channel_id": target_channels[0] if target_channels else None,
            "total_excluded": total_excluded,
            "active_exclusions_triggered": active_exclusions_triggered,
            "filter_exclusions_enabled": filter_exclusions_enabled
        })
        await websocket.close()
        
    except Exception as e:
        await websocket.send_json({"type": "error", "message": str(e)})
        await websocket.close()



def trigger_yacreader_update():
    import subprocess
    alire_dir = os.path.join(PROJECT_DIR, "A_lire_yacreader")
    exe_path = r"C:\Program Files\YACReader\YACReaderLibraryServer.exe"
    if os.path.exists(exe_path):
        try:
            subprocess.Popen([exe_path, "update-library", alire_dir], creationflags=subprocess.CREATE_NO_WINDOW)
        except Exception as e:
            print(f"Erreur update YACReader: {e}")


import shutil

@app.post("/api/add_to_read_local")
async def add_to_read_local(request: Request):
    data = await request.json()
    local_path = data.get("local_path")
    message_id = data.get("message_id")
    filename = data.get("filename")
    
    if not local_path or not os.path.exists(local_path):
        return {"status": "error", "message": "Fichier local introuvable."}
        
    alire_dir = os.path.join(PROJECT_DIR, "A_lire_yacreader")
    os.makedirs(alire_dir, exist_ok=True)
    
    # Copier la BD
    dest_path = os.path.join(alire_dir, filename)
    try:
        shutil.copy2(local_path, dest_path)
    except Exception as e:
        return {"status": "error", "message": str(e)}
        
    # Copier la miniature
    thumb_src = os.path.join(PROJECT_DIR, "thumbs", f"{message_id}.jpg")
    name_no_ext = os.path.splitext(filename)[0]
    thumb_dest = os.path.join(alire_dir, f"{name_no_ext}.jpg")
    
    if os.path.exists(thumb_src):
        try:
            shutil.copy2(thumb_src, thumb_dest)
        except:
            pass
            
    trigger_yacreader_update()
    return {"status": "ok"}

@app.get("/api/list_to_read")
async def list_to_read():
    alire_dir = os.path.join(PROJECT_DIR, "A_lire_yacreader")
    if not os.path.exists(alire_dir):
        return []
        
    files = []
    for f in os.listdir(alire_dir):
        if f.lower().endswith(('.cbz', '.cbr', '.pdf', '.epub', '.rar', '.zip')):
            name_no_ext = os.path.splitext(f)[0]
            thumb_url = ""
            if os.path.exists(os.path.join(alire_dir, f"{name_no_ext}.jpg")):
                thumb_url = f"/alire/{name_no_ext}.jpg"
            files.append({
                "filename": f,
                "thumb_url": thumb_url
            })
    return files

@app.post("/api/remove_to_read")
async def remove_to_read(request: Request):
    data = await request.json()
    filename = data.get("filename")
    if not filename: return {"status": "error"}
    
    alire_dir = os.path.join(PROJECT_DIR, "A_lire_yacreader")
    file_path = os.path.join(alire_dir, filename)
    name_no_ext = os.path.splitext(filename)[0]
    thumb_path = os.path.join(alire_dir, f"{name_no_ext}.jpg")
    
    if os.path.exists(file_path):
        try: os.remove(file_path)
        except: pass
    if os.path.exists(thumb_path):
        try: os.remove(thumb_path)
        except: pass
        
    trigger_yacreader_update()
    return {"status": "ok"}

download_semaphore = None
active_download_tasks = {}
active_downloads_info = {}
connected_download_clients = set()
returned_to_cart_ids = set()

is_download_paused = False
paused_tasks = {}

async def broadcast_download_msg(payload: dict):
    for ws in list(connected_download_clients):
        try:
            await ws.send_json(payload)
        except Exception:
            connected_download_clients.discard(ws)

def get_download_semaphore():
    global download_semaphore
    if download_semaphore is None:
        config_path = os.path.join(PROJECT_DIR, "config.json")
        if os.path.exists(config_path):
            try:
                with open(config_path, "r", encoding="utf-8") as f:
                    c = json.load(f)
                conc = int(c.get("download_concurrency", 3))
            except Exception:
                conc = 3
        else:
            conc = 3
        download_semaphore = asyncio.Semaphore(conc)
    return download_semaphore

async def run_download_task(data: dict):
    global is_download_paused
    msg_id = int(data["message_id"])
    channel = int(data["channel"])
    filename = data["filename"]
    is_to_read = bool(data.get("to_read", False))
    sem = get_download_semaphore()

    active_downloads_info[msg_id] = {
        "message_id": msg_id,
        "channel": channel,
        "filename": filename,
        "to_read": is_to_read,
        "status": "En file d'attente...",
        "current": 0,
        "total": 0
    }
    await broadcast_download_msg({"type": "status", "message_id": msg_id, "filename": filename, "channel": channel, "to_read": is_to_read, "status": "En file d'attente..."})
    file_path = None
    temp_file_path = None

    try:
        async with sem:
            while is_download_paused or paused_tasks.get(msg_id, False):
                await asyncio.sleep(0.5)

            if msg_id in active_downloads_info:
                active_downloads_info[msg_id]["status"] = "Préparation..."
            await broadcast_download_msg({"type": "status", "message_id": msg_id, "filename": filename, "status": "Préparation..."})

            entity = await telegram_client.get_entity(channel)
            message = await telegram_client.get_messages(entity, ids=msg_id)
            if not message or not getattr(message, "document", None):
                raise RuntimeError("Document introuvable sur Telegram")

            config_path = os.path.join(PROJECT_DIR, "config.json")
            dl_dir = os.path.join(PROJECT_DIR, "downloads")
            if os.path.exists(config_path):
                with open(config_path, "r", encoding="utf-8") as f:
                    temp_c = json.load(f)
                    if temp_c.get("download_path"):
                        dl_dir = temp_c.get("download_path")

            os.makedirs(dl_dir, exist_ok=True)
            file_path = os.path.join(dl_dir, filename)
            temp_file_path = file_path + ".part"

            if msg_id in active_downloads_info:
                active_downloads_info[msg_id]["status"] = "Téléchargement..."
            await broadcast_download_msg({"type": "status", "message_id": msg_id, "filename": filename, "status": "Téléchargement..."})

            paused_status_sent = False
            async def progress_cb(current, total):
                nonlocal paused_status_sent
                while is_download_paused or paused_tasks.get(msg_id, False):
                    if not paused_status_sent:
                        paused_status_sent = True
                        if msg_id in active_downloads_info:
                            active_downloads_info[msg_id]["status"] = "En pause ⏸️"
                        await broadcast_download_msg({"type": "status", "message_id": msg_id, "status": "En pause ⏸️"})
                    await asyncio.sleep(0.5)

                if paused_status_sent:
                    paused_status_sent = False
                    if msg_id in active_downloads_info:
                        active_downloads_info[msg_id]["status"] = "Téléchargement..."
                    await broadcast_download_msg({"type": "status", "message_id": msg_id, "status": "Téléchargement..."})

                if msg_id in active_downloads_info:
                    active_downloads_info[msg_id]["current"] = current
                    active_downloads_info[msg_id]["total"] = total
                await broadcast_download_msg({
                    "type": "progress",
                    "message_id": msg_id,
                    "current": current,
                    "total": total
                })

            await telegram_client.download_media(
                message.document,
                file=temp_file_path,
                progress_callback=progress_cb
            )

            if os.path.exists(temp_file_path):
                if os.path.exists(file_path):
                    try: os.remove(file_path)
                    except Exception: pass
                os.rename(temp_file_path, file_path)

            if is_to_read:
                alire_dir = os.path.join(PROJECT_DIR, "A_lire_yacreader")
                os.makedirs(alire_dir, exist_ok=True)
                try: shutil.copy2(file_path, os.path.join(alire_dir, filename))
                except Exception: pass

                thumb_src = os.path.join(PROJECT_DIR, "thumbs", f"{msg_id}.jpg")
                name_no_ext = os.path.splitext(filename)[0]
                thumb_dest = os.path.join(alire_dir, f"{name_no_ext}.jpg")
                if os.path.exists(thumb_src):
                    try: shutil.copy2(thumb_src, thumb_dest)
                    except Exception: pass
                trigger_yacreader_update()

            await broadcast_download_msg({"type": "status", "message_id": msg_id, "status": "Terminé ✅"})
            remove_from_persistent_queue(msg_id)
    except asyncio.CancelledError:
        if msg_id in returned_to_cart_ids:
            returned_to_cart_ids.discard(msg_id)
            await broadcast_download_msg({"type": "returned_to_cart", "message_id": msg_id})
        else:
            await broadcast_download_msg({"type": "status", "message_id": msg_id, "status": "Annulé ❌"})
        if temp_file_path and os.path.exists(temp_file_path):
            try: os.remove(temp_file_path)
            except Exception: pass
    except Exception as e:
        await broadcast_download_msg({"type": "status", "message_id": msg_id, "status": f"Erreur ❌ ({str(e)[:50]})"})
        if temp_file_path and os.path.exists(temp_file_path):
            try: os.remove(temp_file_path)
            except Exception: pass
    finally:
        active_download_tasks.pop(msg_id, None)
        active_downloads_info.pop(msg_id, None)
        paused_tasks.pop(msg_id, None)

@app.websocket("/api/downloads_ws")
async def downloads_ws(websocket: WebSocket):
    global is_download_paused, paused_tasks

    await websocket.accept()
    connected_download_clients.add(websocket)
    get_download_semaphore()

    # Envoyer l'état actuel au client qui vient de se connecter
    try:
        await websocket.send_json({"type": "pause_state", "paused": is_download_paused})
        for info in list(active_downloads_info.values()):
            await websocket.send_json({
                "type": "status",
                "message_id": info["message_id"],
                "filename": info["filename"],
                "channel": info["channel"],
                "to_read": info["to_read"],
                "status": info["status"]
            })
            if info.get("total", 0) > 0:
                await websocket.send_json({
                    "type": "progress",
                    "message_id": info["message_id"],
                    "current": info["current"],
                    "total": info["total"]
                })
    except Exception:
        pass

    try:
        while True:
            data = await websocket.receive_json()
            action = data.get("action")
            if action == "pause_all":
                is_download_paused = True
                await broadcast_download_msg({"type": "pause_state", "paused": True})
            elif action == "resume_all":
                is_download_paused = False
                paused_tasks.clear()
                await broadcast_download_msg({"type": "pause_state", "paused": False})
            elif action == "pause_one":
                mid = data.get("message_id")
                if mid:
                    paused_tasks[int(mid)] = True
            elif action == "resume_one":
                mid = data.get("message_id")
                if mid:
                    paused_tasks.pop(int(mid), None)
            elif action == "download":
                is_download_paused = False
                msg_id = int(data["message_id"])
                returned_to_cart_ids.discard(msg_id)
                if msg_id not in active_download_tasks or active_download_tasks[msg_id].done():
                    task = asyncio.create_task(run_download_task(data))
                    active_download_tasks[msg_id] = task
            elif action == "return_to_cart":
                msg_id = int(data.get("message_id", 0))
                paused_tasks.pop(msg_id, None)
                if msg_id in active_download_tasks:
                    returned_to_cart_ids.add(msg_id)
                    active_download_tasks[msg_id].cancel()
            elif action == "cancel":
                msg_id = int(data.get("message_id", 0))
                paused_tasks.pop(msg_id, None)
                if msg_id in active_download_tasks:
                    active_download_tasks[msg_id].cancel()
                else:
                    await broadcast_download_msg({"type": "status", "message_id": msg_id, "status": "Annulé ❌"})
    except Exception:
        pass
    finally:
        connected_download_clients.discard(websocket)

# Sert le dossier thumbs pour la galerie
app.mount("/thumbs", StaticFiles(directory=os.path.join(PROJECT_DIR, "thumbs")), name="thumbs")
os.makedirs(os.path.join(PROJECT_DIR, "A_lire_yacreader"), exist_ok=True)
app.mount("/alire", StaticFiles(directory=os.path.join(PROJECT_DIR, "A_lire_yacreader")), name="alire")


if __name__ == "__main__":
    import uvicorn
    import sys
    import asyncio
    
    # Cleanup .part files on startup
    import json
    dl_dir = os.path.join(PROJECT_DIR, "downloads")
    config_path = os.path.join(PROJECT_DIR, "config.json")
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                c = json.load(f)
                if c.get("download_path"):
                    dl_dir = c.get("download_path")
        except:
            pass

    dirs_to_clean = [dl_dir]
    for ddir in dirs_to_clean:
        if os.path.exists(ddir):
            for file in os.listdir(ddir):
                if file.endswith(".part"):
                    try:
                        os.remove(os.path.join(ddir, file))
                    except:
                        pass
    
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    uvicorn.run("web_ui:app", host="0.0.0.0", port=8010, reload=True, reload_dirs=[PROJECT_DIR], timeout_graceful_shutdown=2)
