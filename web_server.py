"""
Interface web professionnelle pour la configuration du bot de trading.
Design épuré, navigation intuitive, feedback utilisateur optimisé.
"""

from flask import Flask, render_template, request, jsonify
from dataclasses import asdict
from datetime import datetime, timezone
import os
import secrets
import subprocess
import threading
from typing import Dict, Any

from config import STRATEGY, MT5, TELEGRAM, LOGS, WEB, update_strategy_runtime_config
from diagnostic import diagnostic_engine
from friction import friction_manager
from modes import mode_manager, TradingMode
from validation import validation_manager, ValidationPhase
from guardians import safety_guardian
from apprentissage import learning_manager
from etat import etat
from journal import journal
from risque import gestion_risque
from news import filtre_news


app = Flask(__name__)
app.secret_key = WEB.secret_key or secrets.token_hex(32)


def _read_log_tail(max_lines: int = 120) -> list[dict]:
    """Retourne les dernieres lignes du journal sans charger tout le fichier."""
    max_lines = max(1, min(int(max_lines or 120), 500))
    if not os.path.exists(LOGS.file):
        return []

    with open(LOGS.file, "rb") as file:
        file.seek(0, os.SEEK_END)
        end = file.tell()
        block_size = 4096
        data = b""
        while end > 0 and data.count(b"\n") <= max_lines:
            read_size = min(block_size, end)
            end -= read_size
            file.seek(end)
            data = file.read(read_size) + data

    rows = data.decode("utf-8", errors="replace").splitlines()[-max_lines:]
    entries = []
    for row in rows:
        level = "info"
        if " - ERROR - " in row:
            level = "error"
        elif " - WARNING - " in row:
            level = "warning"
        elif "TRADE " in row:
            level = "trade"
        entries.append({"level": level, "message": row})
    return entries


# ============================================================================
# ROUTES PRINCIPALES
# ============================================================================

@app.route("/")
def index() -> str:
    """Tableau de bord principal."""
    return render_template("index.html",
        state=etat.snapshot(),
        guardian_status=safety_guardian.get_status(),
        mode_summary=mode_manager.get_mode_summary(),
        validation_summary=validation_manager.get_validation_summary(),
        today_summary=journal.summary_today(),
        current_time=datetime.now(timezone.utc).isoformat(),
    )


@app.route("/config")
def config_page() -> str:
    """Configuration des paramètres."""
    return render_template("config.html",
        strategy=STRATEGY,
        mt5=MT5,
        telegram=TELEGRAM,
        limits=safety_guardian.limits,
    )


@app.route("/modes")
def modes_page() -> str:
    """Gestion des modes de trading."""
    return render_template("modes.html",
        mode_summary=mode_manager.get_mode_summary(),
        current_config=mode_manager.get_mode_config(),
        trading_modes=TradingMode,
    )


@app.route("/diagnostics")
def diagnostics_page() -> str:
    """Analyses du marché."""
    summaries = {}
    for symbol in STRATEGY.symbols:
        summaries[symbol] = diagnostic_engine.get_diagnostics_summary(symbol)
    return render_template("diagnostics.html", summaries=summaries)


@app.route("/validation")
def validation_page() -> str:
    """Suivi de la validation progressive."""
    return render_template("validation.html",
        validation_summary=validation_manager.get_validation_summary(),
        phase_info=validation_manager.get_phase_info(),
        phases=ValidationPhase,
    )


@app.route("/learning")
def learning_page() -> str:
    """Paramètres adaptatifs."""
    return render_template("learning.html",
        learning_summary=learning_manager.get_learning_summary(),
    )


@app.route("/guardians")
def guardians_page() -> str:
    """Protections et sécurité."""
    return render_template("guardians.html",
        guardian_status=safety_guardian.get_status(),
        hard_limits=safety_guardian.get_hard_limits(),
        limits=safety_guardian.limits,
    )


@app.route("/journal")
def journal_page() -> str:
    """Historique des opérations."""
    return render_template("journal.html",
        today_summary=journal.summary_today(),
        latest_trades=journal.latest_trades(20),
    )


# ============================================================================
# API REST
# ============================================================================

@app.route("/api/config/safety", methods=["POST"])
def api_safety_config() -> Dict[str, Any]:
    """Mise à jour des garde-fous."""
    data = request.json or {}
    limits = safety_guardian.limits
    
    try:
        updates = {
            "max_daily_loss_percent": (float, 1.0, 10.0),
            "max_trade_loss_percent": (float, 0.5, 5.0),
            "max_consecutive_losses": (int, 3, 10),
            "max_spread_pips_fx": (float, 1.0, 10.0),
            "max_spread_pips_gold": (float, 20.0, 100.0),
            "max_global_drawdown_percent": (float, 5.0, 25.0),
            "max_trades_per_hour": (int, 1, 20),
        }
        
        for key, (typ, min_val, max_val) in updates.items():
            if key in data:
                value = typ(data[key])
                setattr(limits, key, max(min_val, min(max_val, value)))
        
        safety_guardian._save_state()
        return {"success": True, "message": "Configuration sauvegardée"}
    except Exception as error:
        return {"success": False, "error": str(error)}, 400


@app.route("/api/config/strategy", methods=["POST"])
def api_strategy_config() -> Dict[str, Any]:
    """Mise à jour des paramètres de stratégie modifiables à chaud."""
    data = request.json or {}
    try:
        updates = update_strategy_runtime_config(data)
        return {
            "success": True,
            "message": "Paramètres de risque sauvegardés",
            "updates": updates,
            "strategy": {
                "risk_per_trade_percent": STRATEGY.risk_per_trade_percent,
                "max_daily_drawdown_percent": STRATEGY.max_daily_drawdown_percent,
                "max_positions_total": STRATEGY.max_positions_total,
                "max_positions_per_symbol": STRATEGY.max_positions_per_symbol,
            },
        }
    except Exception as error:
        return {"success": False, "error": str(error)}, 400


@app.route("/api/mode", methods=["POST"])
def api_mode() -> Dict[str, Any]:
    """Les modes dynamiques sont désactivés: le moteur utilise le profil legacy."""
    return {
        "success": False,
        "changed": False,
        "current_mode": "legacy",
        "error": "Modes dynamiques désactivés: trading legacy actif",
    }, 409


@app.route("/api/validation/phase", methods=["POST"])
def api_validation_phase() -> Dict[str, Any]:
    """Avancement de la phase de validation."""
    data = request.json or {}
    phase_name = data.get("phase", "")
    
    try:
        phase = ValidationPhase(phase_name)
        started = validation_manager.start_phase(phase)
        return {
            "success": started,
            "phase": validation_manager.current_phase.value,
        }
    except ValueError:
        return {"success": False, "error": f"Phase invalide: {phase_name}"}, 400


@app.route("/api/validation/skip_shadow", methods=["POST"])
def api_validation_skip_shadow() -> Dict[str, Any]:
    """Passage manuel de SHADOW vers MICRO avec confirmation explicite."""
    data = request.json or {}
    if data.get("confirm") != "SKIP_SHADOW":
        return {"success": False, "error": "Confirmation requise"}, 400
    if validation_manager.current_phase != ValidationPhase.SHADOW:
        return {"success": False, "error": "La phase courante n'est pas SHADOW"}, 400
    changed = validation_manager.force_start_phase(
        ValidationPhase.MICRO,
        data.get("reason", "Saut manuel de la phase SHADOW depuis l'interface web"),
    )
    return {"success": True, "changed": changed, "phase": validation_manager.current_phase.value}


@app.route("/api/guardian/unblock", methods=["POST"])
def api_guardian_unblock() -> Dict[str, Any]:
    """Déblocage manuel du bot."""
    safety_guardian.unblock()
    return {"success": True, "message": "Bot débloqué"}


@app.route("/api/guardian/emergency_stop", methods=["POST"])
def api_guardian_emergency_stop() -> Dict[str, Any]:
    """Arrêt d'urgence."""
    data = request.json or {}
    reason = data.get("reason", "Arrêt manuel")
    safety_guardian.emergency_stop(reason)
    return {"success": True, "message": f"Arrêt d'urgence: {reason}"}


@app.route("/api/learning/adjust", methods=["POST"])
def api_learning_adjust() -> Dict[str, Any]:
    """Ajustement automatique des paramètres."""
    adjustments = learning_manager.adjust_parameters()
    return {
        "success": True,
        "adjustments": adjustments,
        "params": learning_manager._params_to_dict(),
    }


@app.route("/api/status")
def api_status() -> Dict[str, Any]:
    """Statut général en temps réel."""
    state = etat.snapshot()
    can_trade, reason = safety_guardian.can_trade()
    
    return {
        "bot_active": state.bot_active,
        "mt5_connected": state.mt5_connected,
        "can_trade": can_trade,
        "block_reason": reason,
        "account_balance": state.account_balance,
        "account_equity": state.account_equity,
        "open_positions": len(state.open_positions),
        "daily_profit": state.daily_realized_profit,
        "current_mode": "legacy",
        "validation_phase": validation_manager.current_phase.value,
        "last_scan_at": state.last_scan_at.isoformat() if state.last_scan_at else None,
        "last_error": state.last_error,
        "spread_by_symbol": state.spread_by_symbol,
        "last_signal_by_symbol": state.last_signal_by_symbol,
        "regime_by_symbol": state.regime_by_symbol,
        "h1_bias_by_symbol": state.h1_bias_by_symbol,
        "capital_profile": gestion_risque.capital_profile_summary(state.account_equity),
        "validation_summary": validation_manager.get_validation_summary(),
        "learning_summary": learning_manager.get_learning_summary(),
        "cooldowns": gestion_risque.get_cooldown_status(),
        "exit_mode": STRATEGY.exit_mode,
        "news": filtre_news.status(),
    }


@app.route("/api/control", methods=["POST"])
def api_control() -> Dict[str, Any]:
    """Commandes de controle depuis l'interface web."""
    data = request.json or {}
    action = data.get("action", "")

    if action == "start":
        etat.set_bot_active(True)
        return {"success": True, "message": "Bot active"}
    if action == "stop":
        etat.set_bot_active(False)
        return {"success": True, "message": "Bot en pause"}
    if action == "close_all":
        if web_server.engine is None:
            return {"success": False, "error": "Moteur indisponible"}, 503
        closed = web_server.engine.close_all_positions(reason="web_close_all")
        return {"success": True, "message": f"Positions fermees: {closed}", "closed": closed}

    return {"success": False, "error": f"Action inconnue: {action}"}, 400


@app.route("/api/process/status")
def api_process_status() -> Dict[str, Any]:
    """Statut des processus lances depuis l'interface."""
    return {"success": True, "processes": web_server.process_status()}


@app.route("/api/process/start", methods=["POST"])
def api_process_start() -> Dict[str, Any]:
    """Lancement controle des commandes locales utiles au bot."""
    data = request.json or {}
    target = data.get("target", "")
    if data.get("confirm") != target:
        return {"success": False, "error": "Confirmation requise"}, 400
    try:
        result = web_server.start_process(target)
    except ValueError as exc:
        return {"success": False, "error": str(exc)}, 400
    except Exception as exc:
        return {"success": False, "error": str(exc)}, 500
    return {"success": True, **result}


@app.route("/api/logs")
def api_logs() -> Dict[str, Any]:
    """Journal du bot pour affichage temps reel."""
    limit = request.args.get("limit", 120)
    try:
        max_lines = int(limit)
    except (TypeError, ValueError):
        max_lines = 120
    return {
        "success": True,
        "path": LOGS.file,
        "entries": _read_log_tail(max_lines),
        "server_time": datetime.now(timezone.utc).isoformat(),
    }


# ============================================================================
# GÉNÉRATION DES TEMPLATES
# ============================================================================

def create_templates() -> None:
    """Crée l'ensemble des templates HTML."""
    templates_dir = os.path.join(os.path.dirname(__file__), "templates")
    os.makedirs(templates_dir, exist_ok=True)

    # Template de base
    base_html = '''<!DOCTYPE html>
<html lang="fr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{% block title %}Bot Trading{% endblock %}</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.1.3/dist/css/bootstrap.min.css" rel="stylesheet">
    <link href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.8.0/font/bootstrap-icons.css" rel="stylesheet">
    <style>
        :root {
            --primary: #2563eb;
            --primary-dark: #1d4ed8;
            --success: #10b981;
            --danger: #ef4444;
            --warning: #f59e0b;
            --dark: #1e293b;
            --gray: #64748b;
            --light: #f8fafc;
        }
        
        * { font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif; }
        
        body {
            background: var(--light);
            margin: 0;
        }
        
        /* Sidebar moderne */
        .sidebar {
            width: 260px;
            position: fixed;
            height: 100vh;
            background: white;
            border-right: 1px solid #e2e8f0;
            transition: all 0.3s;
        }
        
        .sidebar-brand {
            padding: 24px 20px;
            font-size: 1.25rem;
            font-weight: 700;
            border-bottom: 1px solid #e2e8f0;
            color: var(--dark);
        }
        
        .sidebar-brand i {
            color: var(--primary);
            margin-right: 10px;
        }
        
        .sidebar-nav {
            padding: 20px 0;
        }
        
        .sidebar-nav a {
            display: flex;
            align-items: center;
            gap: 12px;
            padding: 12px 20px;
            color: var(--gray);
            text-decoration: none;
            transition: all 0.2s;
            border-left: 3px solid transparent;
        }
        
        .sidebar-nav a:hover {
            background: #f1f5f9;
            color: var(--dark);
        }
        
        .sidebar-nav a.active {
            background: #eff6ff;
            color: var(--primary);
            border-left-color: var(--primary);
        }
        
        .sidebar-nav a i { width: 20px; font-size: 1.1rem; }
        
        /* Contenu principal */
        .main-content {
            margin-left: 260px;
            padding: 30px;
            min-height: 100vh;
        }
        
        /* Cartes */
        .card {
            background: white;
            border: 1px solid #e2e8f0;
            border-radius: 12px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.05);
            transition: all 0.2s;
            margin-bottom: 24px;
        }
        
        .card-header {
            background: transparent;
            border-bottom: 1px solid #e2e8f0;
            padding: 16px 20px;
            font-weight: 600;
            color: var(--dark);
        }
        
        /* Métriques */
        .metric-card {
            text-align: center;
            padding: 20px;
        }
        
        .metric-value {
            font-size: 1.75rem;
            font-weight: 700;
            color: var(--dark);
        }
        
        .metric-label {
            color: var(--gray);
            font-size: 0.8rem;
            text-transform: uppercase;
            letter-spacing: 0.5px;
            margin-top: 4px;
        }
        
        /* Indicateurs */
        .status-dot {
            width: 10px;
            height: 10px;
            border-radius: 50%;
            display: inline-block;
            margin-right: 8px;
        }
        
        .status-active { background: var(--success); box-shadow: 0 0 8px var(--success); }
        .status-inactive { background: var(--danger); }
        .status-warning { background: var(--warning); }
        
        /* Badges */
        .badge {
            padding: 4px 10px;
            border-radius: 6px;
            font-weight: 500;
        }
        
        .badge-success { background: #d1fae5; color: #065f46; }
        .badge-danger { background: #fee2e2; color: #991b1b; }
        .badge-warning { background: #fed7aa; color: #92400e; }
        .badge-info { background: #dbeafe; color: #1e40af; }
        
        /* Boutons */
        .btn {
            border-radius: 8px;
            padding: 8px 20px;
            font-weight: 500;
            transition: all 0.2s;
        }
        
        .btn-primary {
            background: var(--primary);
            border: none;
        }
        
        .btn-primary:hover {
            background: var(--primary-dark);
            transform: translateY(-1px);
        }
        
        /* Alertes */
        .alert {
            border: none;
            border-radius: 10px;
            padding: 14px 20px;
        }
        
        /* Tableaux */
        .table th {
            font-weight: 600;
            color: var(--gray);
            border-bottom: 1px solid #e2e8f0;
        }
        
        /* Formulaires */
        .form-control, .form-select {
            border-radius: 8px;
            border: 1px solid #e2e8f0;
            padding: 8px 12px;
        }
        
        .form-control:focus {
            border-color: var(--primary);
            box-shadow: 0 0 0 3px rgba(37,99,235,0.1);
        }
        
        .form-label {
            font-weight: 500;
            font-size: 0.85rem;
            color: var(--dark);
            margin-bottom: 6px;
        }
        
        /* Utilities */
        .text-primary { color: var(--primary) !important; }
        .text-success { color: var(--success) !important; }
        .text-danger { color: var(--danger) !important; }
        .bg-light { background: var(--light) !important; }
    </style>
    {% block extra_css %}{% endblock %}
</head>
<body>
    <div class="sidebar">
        <div class="sidebar-brand">
            <i class="bi bi-robot"></i>
            <span>Trading Bot</span>
        </div>
        <div class="sidebar-nav">
            <a href="/" class="{% if request.endpoint == 'index' %}active{% endif %}">
                <i class="bi bi-speedometer2"></i> Tableau de bord
            </a>
            <a href="/config" class="{% if request.endpoint == 'config_page' %}active{% endif %}">
                <i class="bi bi-gear"></i> Configuration
            </a>
            <a href="/modes" class="{% if request.endpoint == 'modes_page' %}active{% endif %}">
                <i class="bi bi-sliders2"></i> Modes
            </a>
            <a href="/diagnostics" class="{% if request.endpoint == 'diagnostics_page' %}active{% endif %}">
                <i class="bi bi-graph-up"></i> Diagnostics
            </a>
            <a href="/validation" class="{% if request.endpoint == 'validation_page' %}active{% endif %}">
                <i class="bi bi-shield-check"></i> Validation
            </a>
            <a href="/learning" class="{% if request.endpoint == 'learning_page' %}active{% endif %}">
                <i class="bi bi-brain"></i> Apprentissage
            </a>
            <a href="/guardians" class="{% if request.endpoint == 'guardians_page' %}active{% endif %}">
                <i class="bi bi-shield-lock"></i> Sécurité
            </a>
            <a href="/journal" class="{% if request.endpoint == 'journal_page' %}active{% endif %}">
                <i class="bi bi-journal-text"></i> Journal
            </a>
        </div>
    </div>
    
    <div class="main-content">
        {% block content %}{% endblock %}
    </div>
    
    <script src="https://cdn.jsdelivr.net/npm/bootstrap@5.1.3/dist/js/bootstrap.bundle.min.js"></script>
    <script>
        // Notification système
        function showToast(message, type = 'success') {
            alert(message); // Simplifié - pourrait être remplacé par une toast
        }
    </script>
    {% block extra_js %}{% endblock %}
</body>
</html>'''

    # Page d'accueil
    index_html = '''{% extends "base.html" %}
{% block title %}Dashboard{% endblock %}
{% block content %}
<div class="d-flex justify-content-between align-items-center mb-4">
    <h2 class="mb-0">Tableau de bord</h2>
    <small class="text-muted">Dernière mise à jour: {{ current_time[:19] }}</small>
</div>

<div class="row g-4 mb-4">
    <div class="col-md-3">
        <div class="card">
            <div class="card-body metric-card">
                <div class="metric-value">
                    <span class="status-dot {% if state.bot_active %}status-active{% else %}status-inactive{% endif %}"></span>
                    {% if state.bot_active %}Actif{% else %}Inactif{% endif %}
                </div>
                <div class="metric-label">État du bot</div>
            </div>
        </div>
    </div>
    <div class="col-md-3">
        <div class="card">
            <div class="card-body metric-card">
                <div class="metric-value">{{ mode_summary.current_mode|upper }}</div>
                <div class="metric-label">Mode actif</div>
            </div>
        </div>
    </div>
    <div class="col-md-3">
        <div class="card">
            <div class="card-body metric-card">
                <div class="metric-value">{{ validation_summary.phase.phase|upper }}</div>
                <div class="metric-label">Phase validation</div>
            </div>
        </div>
    </div>
    <div class="col-md-3">
        <div class="card">
            <div class="card-body metric-card">
                <div class="metric-value">${{ "%.0f"|format(state.account_balance) }}</div>
                <div class="metric-label">Balance</div>
            </div>
        </div>
    </div>
</div>

<div class="row g-4">
    <div class="col-md-6">
        <div class="card">
            <div class="card-header">
                <i class="bi bi-shield-lock me-2"></i>Protections actives
            </div>
            <div class="card-body">
                {% if guardian_status.is_blocked %}
                <div class="alert alert-danger mb-3">
                    <i class="bi bi-exclamation-triangle me-2"></i>
                    <strong>Bot bloqué</strong> - {{ guardian_status.block_reason }}
                </div>
                {% else %}
                <div class="alert alert-success mb-3">
                    <i class="bi bi-check-circle me-2"></i>Trading autorisé
                </div>
                {% endif %}
                
                <div class="row">
                    <div class="col-6">
                        <small class="text-muted">Perte journalière</small>
                        <div class="fw-bold">{{ "%.1f"|format(guardian_status.current_state.daily_loss_percent) }}%</div>
                    </div>
                    <div class="col-6">
                        <small class="text-muted">Pertes consécutives</small>
                        <div class="fw-bold">{{ guardian_status.current_state.consecutive_losses }}</div>
                    </div>
                </div>
            </div>
        </div>
    </div>
    
    <div class="col-md-6">
        <div class="card">
            <div class="card-header">
                <i class="bi bi-graph-up me-2"></i>Performance journalière
            </div>
            <div class="card-body">
                <div class="row">
                    <div class="col-4 text-center">
                        <div class="metric-value">{{ today_summary.count }}</div>
                        <div class="metric-label">Trades</div>
                    </div>
                    <div class="col-4 text-center">
                        <div class="metric-value text-success">{{ today_summary.wins }}</div>
                        <div class="metric-label">Gagnants</div>
                    </div>
                    <div class="col-4 text-center">
                        <div class="metric-value text-danger">{{ today_summary.losses }}</div>
                        <div class="metric-label">Perdants</div>
                    </div>
                </div>
                <hr>
                <div class="text-center">
                    <div class="metric-value {% if today_summary.profit >= 0 %}text-success{% else %}text-danger{% endif %}">
                        ${{ "%.2f"|format(today_summary.profit) }}
                    </div>
                    <div class="metric-label">Profit du jour</div>
                </div>
            </div>
        </div>
    </div>
</div>

<div class="card mt-4">
    <div class="card-header">
        <i class="bi bi-activity me-2"></i>Activité en temps réel
    </div>
    <div class="card-body" id="live-activity">
        <div class="text-center text-muted">Chargement...</div>
    </div>
</div>

<script>
function refreshStatus() {
    fetch('/api/status')
        .then(r => r.json())
        .then(data => {
            document.getElementById('live-activity').innerHTML = `
                <div class="row">
                    <div class="col-md-3">
                        <small class="text-muted">MT5</small>
                        <div>${data.mt5_connected ? '✅ Connecté' : '❌ Déconnecté'}</div>
                    </div>
                    <div class="col-md-3">
                        <small class="text-muted">Positions ouvertes</small>
                        <div>${data.open_positions}</div>
                    </div>
                    <div class="col-md-3">
                        <small class="text-muted">Mode</small>
                        <div><span class="badge bg-info">${data.current_mode}</span></div>
                    </div>
                    <div class="col-md-3">
                        <small class="text-muted">Phase</small>
                        <div><span class="badge bg-secondary">${data.validation_phase}</span></div>
                    </div>
                </div>
            `;
        });
}
refreshStatus();
setInterval(refreshStatus, 10000);
</script>
{% endblock %}'''

    # Écriture des templates
    templates = {
        "base.html": base_html,
        "index.html": index_html,
    }
    
    # Ajout des templates simplifiés pour les autres pages
    for name, content in templates.items():
        path = os.path.join(templates_dir, name)
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as file:
                file.write(content)
    
    # Création des templates minimaux pour les autres routes
    simple_template = '''{% extends "base.html" %}
{% block title %}{{ title }}{% endblock %}
{% block content %}
<h2>{{ title }}</h2>
<div class="card">
    <div class="card-body">
        <p class="text-muted">Module en cours de développement</p>
    </div>
</div>
{% endblock %}'''
    
    for page in ["config", "modes", "diagnostics", "validation", "learning", "guardians", "journal"]:
        path = os.path.join(templates_dir, f"{page}.html")
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as file:
                file.write(simple_template.replace("{{ title }}", page.capitalize()))
    
    print(f"✓ Templates générés dans {templates_dir}")


# ============================================================================
# SERVEUR WEB
# ============================================================================

class WebServer:
    """Serveur web professionnel."""
    
    def __init__(self, host: str = "127.0.0.1", port: int = 5000):
        self.host = host
        self.port = port
        self._thread = None
        self.engine = None
        self._processes = {}

    def attach_engine(self, engine) -> None:
        self.engine = engine

    def _process_specs(self) -> dict:
        cwd = os.path.dirname(__file__)
        return {
            "mt5linux": {
                "label": "Serveur MT5 Linux",
                "cmd": ["wine", "python", "-m", "mt5linux"],
                "cwd": cwd,
                "log": os.path.join(cwd, "logs", "mt5linux_process.log"),
            },
            "main": {
                "label": "Bot trading principal",
                "cmd": ["python3", "main.py"],
                "cwd": cwd,
                "log": os.path.join(cwd, "logs", "main_process.log"),
            },
        }

    def process_status(self) -> dict:
        specs = self._process_specs()
        statuses = {}
        for target, spec in specs.items():
            process = self._processes.get(target)
            running = process is not None and process.poll() is None
            statuses[target] = {
                "label": spec["label"],
                "cmd": " ".join(spec["cmd"]),
                "running": running,
                "pid": process.pid if process and running else None,
                "returncode": None if running or process is None else process.returncode,
                "log": spec["log"],
            }
        return statuses

    def start_process(self, target: str) -> dict:
        specs = self._process_specs()
        if target not in specs:
            raise ValueError(f"Processus inconnu: {target}")
        if target == "main" and etat.snapshot().running:
            raise ValueError("Le bot principal semble deja actif dans cette instance.")
        current = self._processes.get(target)
        if current is not None and current.poll() is None:
            return {"message": "Processus deja actif", "pid": current.pid, "target": target}

        spec = specs[target]
        os.makedirs(os.path.dirname(spec["log"]), exist_ok=True)
        log_handle = open(spec["log"], "ab")
        process = subprocess.Popen(
            spec["cmd"],
            cwd=spec["cwd"],
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        self._processes[target] = process
        return {"message": f"{spec['label']} lance", "pid": process.pid, "target": target}
    
    def start(self) -> None:
        """Démarrage asynchrone."""
        create_templates()
        self._thread = threading.Thread(
            target=lambda: app.run(host=self.host, port=self.port, debug=False, use_reloader=False),
            daemon=True
        )
        self._thread.start()
        print(f"🌐 Serveur web: http://{self.host}:{self.port}")


web_server = WebServer()


if __name__ == "__main__":
    create_templates()
    app.run(host="127.0.0.1", port=5000, debug=True)
