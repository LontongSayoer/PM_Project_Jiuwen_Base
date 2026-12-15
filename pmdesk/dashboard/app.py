"""Local dashboard. Reads the desk and records the PM's clicks; it never starts an agent."""

from urllib.parse import urlparse

from flask import Flask, jsonify, render_template, request

from pmdesk import db, decisions, memory, novelty, portfolio, trades
from pmdesk.settings import DeskError, config

LOCAL = {"127.0.0.1", "localhost"}
CSP = ("default-src 'self'; script-src 'self' https://s3.tradingview.com; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "frame-src https://*.tradingview.com https://*.tradingview-widget.com; connect-src 'self'; frame-ancestors 'none'")


def state() -> dict:
    """Everything the screens list, without the heavy per-strategy detail."""
    with db.connect(write=False) as con:
        strategies = []
        for s in db.rows(con, "SELECT * FROM strategies ORDER BY id DESC"):
            test = db.one(con, "SELECT verdict, kind, created_at FROM backtests WHERE strategy_id=? ORDER BY id DESC LIMIT 1", s["id"])
            review = db.one(con, "SELECT verdict FROM execution_reviews WHERE strategy_id=? ORDER BY id DESC LIMIT 1", s["id"])
            strategies.append(s | {"backtest": test, "execution": review, "rejection_reason": novelty.rejection_reason(con, s["id"])})
        snap = db.one(con, "SELECT * FROM macro_snapshots ORDER BY id DESC LIMIT 1")
        return {
            "strategies": strategies, "macro": snap,
            "portfolio": db.one(con, "SELECT * FROM portfolio_proposals ORDER BY id DESC LIMIT 1"),
            "decisions": db.rows(con, "SELECT * FROM decisions ORDER BY id DESC LIMIT 60"),
            "assumptions": db.rows(
                con, "SELECT a.*, s.title, s.status AS stage FROM assumptions a JOIN strategies s ON s.id=a.strategy_id ORDER BY a.id DESC"),
            "reports": db.rows(con, "SELECT * FROM reports WHERE kind IN ('morning','portfolio') ORDER BY id DESC LIMIT 12"),
            "attempts": db.rows(
                con, "SELECT created_at, analyst, title, outcome, match_id, score FROM attempts WHERE outcome='refused' ORDER BY id DESC LIMIT 20"),
            "mandate": config("mandate"),
        }


def detail(strategy_id: int) -> dict:
    with db.connect(write=False) as con:
        s = db.strategy(con, strategy_id)
        return s | {
            "backtests": db.rows(con, "SELECT * FROM backtests WHERE strategy_id=? ORDER BY id DESC", strategy_id),
            "reviews": db.rows(con, "SELECT * FROM execution_reviews WHERE strategy_id=? ORDER BY id DESC", strategy_id),
            "decisions": db.rows(con, "SELECT * FROM decisions WHERE strategy_id=? ORDER BY id DESC", strategy_id),
            "assumptions": db.rows(con, "SELECT * FROM assumptions WHERE strategy_id=?", strategy_id),
            "reports": db.rows(con, "SELECT * FROM reports WHERE ref_id=? AND kind IN ('qr','execution') ORDER BY id DESC", strategy_id),
        }


def create_app() -> Flask:
    app = Flask(__name__)

    @app.before_request
    def local_only():
        # The Host check stops other sites reaching us by DNS rebinding; the header and Origin checks stop forged clicks.
        if urlparse(f"//{request.host}").hostname not in LOCAL:
            return jsonify(error="local access only"), 403
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if request.headers.get("X-PM-Desk") != "1" or (origin and urlparse(origin).netloc != request.host):
                return jsonify(error="request did not come from the dashboard"), 403
        return None

    @app.after_request
    def headers(response):
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(DeskError)
    def desk_error(exc):
        return jsonify(error=str(exc)), 400

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/state")
    def api_state():
        return jsonify(state())

    @app.get("/api/strategy/<int:strategy_id>")
    def api_strategy(strategy_id):
        return jsonify(detail(strategy_id))

    @app.get("/api/strategy/<int:strategy_id>/trades")
    def api_trades(strategy_id):
        with db.connect(write=False) as con:
            return jsonify(trades.chart_data(con, strategy_id))

    @app.get("/api/book")
    def api_book():
        with db.connect(write=False) as con:
            return jsonify(portfolio.mark(con))

    def body() -> dict:
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get("id"), int):
            raise DeskError("bad request")
        return data

    @app.post("/api/decide")
    def api_decide():
        data = body()
        with db.connect() as con:
            out = decisions.decide(con, data["id"], str(data.get("action", "")), str(data.get("reason") or ""), via="dashboard")
            memory.export(con)
        return jsonify(out)

    @app.post("/api/portfolio")
    def api_portfolio():
        data = body()
        if not isinstance(data.get("accept"), bool):
            raise DeskError("bad request")
        with db.connect() as con:
            out = portfolio.decide(con, data["id"], data["accept"], str(data.get("reason") or ""), via="dashboard")
            memory.export(con)
        return jsonify(out)

    return app


def serve(port: int) -> None:
    print(f"PM Desk: http://127.0.0.1:{port}  (Ctrl+C to stop)")
    create_app().run(host="127.0.0.1", port=port, debug=False, threaded=True)
