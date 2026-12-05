import os
import math
import random
import ctypes
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
import asyncio
from collections import defaultdict
import websockets
import chess
import chess.engine
import chess.variant
import json
import chess.polyglot

# Own modules
import settings
import eco
import voice
import drawing
import books
from common import *

DEBUG = True


class GameObject:
    def __init__(self, board):
        self.board: chess.Board = board
        self.engine: chess.engine.EngineProtocol = None
        self.transport: asyncio.transports.SubprocessTransport = None
        self.missed_moves = False
        self.side = WHITE
        self.running = True
        self.arrows = defaultdict(list)
        self.analysing = False
        self.eco = ""

    def should_run(self):
        run_for = settings.config.getint("gui", "run")
        side = self.side
        turn = self.board.turn

        if not self.running:
            return False
        if self.board.is_game_over():
            return False
        if (run_for == ME and side != turn) or (run_for == OPPONENT and side == turn):
            return False
        return True


def read_book(book, opening_moves, board, line, response):
    eol = True
    with chess.polyglot.open_reader(book) as reader:
        for entry in reader.find_all(board, minimum_weight=0):
            eol = False
            new_line = line.copy()
            new_line.append(entry)
            if response:
                opening_moves.append(new_line)
            else:
                board.push(entry.move)
                read_book(book, opening_moves, board, new_line, True)
                board.pop()
    if eol and len(line) > 0:
        opening_moves.append(line)


async def close_engine(game):
    if game.engine is not None:
        print("Closing engine.")
        try:
            await game.engine.quit()
        except Exception as err:
            print("Error while quitting engine")
            if DEBUG:
                print(err)
        game.engine = None
        game.transport = None
        game.analysis = False


async def configure_engine(engine):
    if engine is not None:
        for key, value in settings.engine_config["engine"].items():
            option = engine.options[key]
            if not option.is_managed():
                await engine.configure({key: value})


async def start_engine(game, ws):
    if game.engine is None:
        try:
            engine_path = settings.config.get("gui", "engine_path")
            game.transport, game.engine = await chess.engine.popen_uci(engine_path)
        except (FileNotFoundError, OSError) as err:
            await ws.send(serialize_message("error", "Engine path: " + err.strerror))
        await configure_engine(game.engine)


async def run_engine(uid, ws):
    game: GameObject = games[uid]
    board = game.board.copy()
    await start_engine(game, ws)
    if not game.should_run():
        return

    # Reset old arrows when engine is about to run
    game.arrows.clear()
    # print(board)
    limit: chess.engine.Limit = chess.engine.Limit()
    use_depth = settings.config.getboolean("gui", "use_depth")
    use_time = settings.config.getboolean("gui", "use_time")
    use_nodes = settings.config.getboolean("gui", "use_nodes")
    if use_depth:
        limit.depth = settings.config.getint("gui", "depth")
    if use_time:
        limit.time = settings.config.getfloat("gui", "time")
    if use_nodes:
        limit.nodes = settings.config.getint("gui", "nodes")

    if not use_depth and not use_time and not use_nodes:
        limit.depth = 8
        await ws.send(serialize_message("error", "No limit set, using default depth of 8"))

    if settings.config.getboolean("gui", "clear_log"):
        try:
            debug_log_file = settings.engine_config.get("engine", "debug log file")
            open(debug_log_file, "w").close()
        except Exception:
            pass

    # Set latest ECO for current board
    eco_name = eco.get_name(board.epd())
    if eco_name != "":
        game.eco = eco_name

    # Look for opening moves from books
    opening_moves = []
    if settings.config.getboolean("gui", "use_book"):
        bookfiles = books.load_books("books")
        for bookfile in bookfiles:
            read_book(bookfile, opening_moves, board, [], 0)

    if len(opening_moves) > 0:
        opening_moves = sorted(opening_moves, key=lambda x: sum([y.weight for y in x]), reverse=True)

        best_san = board.san(opening_moves[0][0].move)
        best_piece = chess.piece_name(board.piece_at(opening_moves[0][0].move.from_square).piece_type).capitalize()
        mate_in = None

        opening_dict = defaultdict(list)

        for move, *reply in opening_moves:
            reply = reply[0] if len(reply) > 0 else None
            raw_keys = [x.raw_move for x in opening_dict]
            raw_key = move.raw_move

            # If the raw has already been added
            if raw_key in raw_keys:
                # No need to do anything if there is no reply anyway
                if reply:
                    # Find the raw move and append reply to there instead
                    existing_key = None
                    for key in opening_dict:
                        if key.raw_move == raw_key:
                            existing_key = key
                    if existing_key:
                        # Check if the list contains raw_move of the reply already
                        raw_moves = [x.raw_move for x in opening_dict[existing_key]]
                        raw_move = reply.raw_move
                        if raw_move not in raw_moves:
                            opening_dict[key].append(reply)
            else:
                if reply:
                    opening_dict[move].append(reply)
                else:
                    opening_dict[move] = []

        multi_pv = []
        list_index = 0
        for move, replies in opening_dict.items():
            list_index += 1
            score = move.weight
            pv = []
            lan = []
            pv.append(board.san(move.move))
            lan.append(board.lan(move.move))
            arrow = drawing.get_arrow(move.move, board.turn, 0)
            game.arrows[list_index].append(arrow)
            board.push(move.move)
            # Get EPD after the first push is moved
            epd = board.epd()
            opponents_turn = board.turn
            for reply in replies:
                pv.append(board.san(reply.move))
                lan.append(board.lan(reply.move))
                arrow = drawing.get_arrow(reply.move, opponents_turn, 1)
                game.arrows[list_index].append(arrow)
            # Unwind the move stack
            board.pop()
            line = {
                "multipv": list_index,
                "score": score,
                "pv": pv,
                "lan": lan,
                "eco": eco.get_name(epd),
            }

            multi_pv.append(line)
        await ws.send(
            serialize_message(
                "multipv", {"multipv": multi_pv, "turn": board.turn, "current_eco": game.eco, "book": True, "best_piece": best_piece}
            )
        )
    else:
        # If there no opening moves were found, use engine to analyse instead
        if game.engine is None:
            print("Trying to analyse but engine has not been initialized, check engine path.")
            await ws.send(serialize_message("error", "Trying to analyse but engine has not been initialized, check engine path."))
            return

        multi_pv = settings.config.getint("gui", "multipv")
        print("Starting analysis with limit", limit, "for", multi_pv, "pv(s)")
        try:
            game.analysing = True
            results = await game.engine.analyse(board=board, limit=limit, multipv=multi_pv, game=uid, info=chess.engine.INFO_ALL)
        except Exception as err:
            print("Engine analysis failed.")
            if DEBUG:
                print(err)
            return
        finally:
            game.analysing = False

        if results is None or results[0] is None:
            print("Analysis stopped before results, returning...")
            return

        best_move = results[0].pv[0]
        best_san = board.san(best_move)
        best_piece = chess.piece_name(board.piece_at(best_move.from_square).piece_type).capitalize()
        mate_in = results[0].score.relative.moves if results[0].score.is_mate() else None

        multipv_data = []
        for multi_pv in results:
            move_counter = 0
            pv = []
            lan_pv = []
            epd = ""

            for index, move in enumerate(multi_pv.pv):
                san = board.san(move)
                lan = board.lan(move)
                arrow = drawing.get_arrow(move, board.turn, move_counter // 2)
                pv_index = 1 if multi_pv.multipv is None else multi_pv.multipv
                game.arrows[pv_index].append(arrow)

                pv.append(san)
                lan_pv.append(lan)
                board.push(move)

                # Get EPD for the first move
                if index == 0:
                    epd = board.epd()

                move_counter += 1

            for _ in range(move_counter):
                board.pop()

            if multi_pv.score.is_mate():
                score = "#" + str(multi_pv.score.relative.moves)
            else:
                score = multi_pv.score.relative.cp

            unit = {
                "multipv": multi_pv.multipv,
                "pv": pv,
                "lan": lan_pv,
                "score": score,
                "eco": eco.get_name(epd),
            }
            multipv_data.append(unit)
        await ws.send(
            serialize_message(
                "multipv", {"multipv": multipv_data, "turn": board.turn, "current_eco": game.eco, "book": False, "best_piece": best_piece},
            )
        )

    if DEBUG:
        print("Best move:", best_piece if settings.config.getboolean("gui", "piece_only") else best_san)
        if mate_in is not None:
            print("Mate in", mate_in)

    if settings.config.getboolean("gui", "draw_board"):
        svg = drawing.draw_svg_board(game, 1)
        await ws.send(serialize_message("board", svg))

    if settings.config.getboolean("gui", "use_voice"):
        if settings.config.getboolean("gui", "piece_only"):
            voice.say(best_piece, True)
        else:
            voice.say(best_san, False)
    game.missed_moves = False


async def update_board(game, data, uid, ws, fen):
    game.board.reset()
    if fen:
        game.board.set_fen(data)
    else:
        for move in data:
            try:
                game.board.push_san(move)
            except ValueError as err:
                print(err)
    await run_engine(uid, ws)


async def initialize_engine_settings(ws):
    engine_path = settings.config.get("gui", "engine_path")
    if os.path.exists(engine_path):
        dummy = chess.engine.SimpleEngine.popen_uci(engine_path)
        settings.initialize_engine_settings_file(dummy)
        await settings.send_engine_settings(ws, dummy)
        dummy.quit()
    else:
        print("Invalid engine path.")
        await ws.send(serialize_message("error", "Invalid engine path."))


async def handle_message(message, uid, ws):
    try:
        # Initialize game object with a new board
        if uid not in games:
            games[uid] = GameObject(chess.Board())

        # Shorthand for the game
        game = games[uid]

        # Parse json message
        data = json.loads(message)

        # Handle setting changes before engine is initialized
        if data["type"] == "setting":
            rerun_engine = await settings.update_settings(data["data"], game, ws, uid)
            if rerun_engine == CLOSE:
                await close_engine(game)

            if data["data"]["key"] == "engine_path":
                # Re-initialize engine settings file, and send engine settings to client if engine path was changed.
                await close_engine(game)
                try:
                    await initialize_engine_settings(ws)
                except Exception as err:
                    print("Initializing engine failed.")
                    if DEBUG:
                        print(err)

            if rerun_engine == RERUN:
                await run_engine(uid, ws)

        elif data["type"] == "engine_setting":
            await settings.update_engine_settings(data["data"])
            await run_engine(uid, ws)

        elif data["type"] == "moves":
            await update_board(game, data["data"], uid, ws, False)

        elif data["type"] == "fen":
            await update_board(game, data["data"], uid, ws, True)

        elif data["type"] == "clear_hash":
            if game.engine is not None:
                print("Clearing hash...")
                await game.engine.configure({"Clear Hash": True})

        elif data["type"] == "draw_svg":
            print("Drawing board for PV", data["data"])
            svg = drawing.draw_svg_board(game, data["data"])
            await ws.send(serialize_message("board", svg))

        elif "type" in data:
            print("Unknown type", data["type"])

        else:
            print("Unknown message", data)
    except websockets.ConnectionClosed as err:
        print("WebSocket connection closed inside message handler.")
        if DEBUG:
            print(err)
        await cleanup(uid)
    except Exception as err:
        print("Something went wrong. Keep trying...")
        if DEBUG:
            print(err)


async def connection_handler(websocket, path):
    try:
        print("Client connected", path)
        # Send default settings values to client
        await settings.send_settings(websocket)

        # Send engine settings to client
        await initialize_engine_settings(websocket)

        async for message in websocket:
            asyncio.create_task(handle_message(message, path, websocket))

        print("Connection closed", path)
        await cleanup(path)
    except websockets.ConnectionClosed as err:
        print("WebSocket connection closed in exception.")
        if DEBUG:
            print(err)
        await cleanup(path)


async def cleanup(uid):
    if uid in games:
        await close_engine(games[uid])
        del games[uid]


http_sessions = {}
analyze_engine = None
analyze_lock = asyncio.Lock()
current_analyze_elo = None
streamproof_overlay = None


def _build_line_entry(board, best, raw_score, pv_moves):
    if raw_score is not None:
        sc = raw_score.white()
        if sc.is_mate():
            m = sc.mate()
            score_str = f"#{m}" if m < 0 else f"#+{m}"
            cp_val, mate_val = None, m
        else:
            cp_val = sc.score()
            score_str = f"{cp_val / 100:+.2f}"
            mate_val = None
    else:
        score_str, cp_val, mate_val = "+0.00", 0, None

    temp_board = board.copy()
    san_pv = []
    for mv in (pv_moves or [best])[:6]:
        if mv in temp_board.legal_moves:
            san_pv.append(temp_board.san(mv))
            temp_board.push(mv)
        else:
            break
    return {
        "move": best.uci(),
        "san": board.san(best),
        "score": score_str,
        "cp": cp_val,
        "mate": mate_val,
        "pv": san_pv,
    }


def _eval_to_rel_cp(raw_score, turn):
    if raw_score is None:
        return 0
    sc = raw_score.pov(turn)
    if sc.is_mate():
        m = sc.mate()
        return (10000 - abs(m) * 50) if m > 0 else (-10000 + abs(m) * 50)
    return sc.score()


async def _pick_human_lines(board, engine, limit, elo, multipv):
    # Single MultiPV=6 pass is fast (<250ms) and gives rich candidate spread for human sampling
    num_cand = min(6, board.legal_moves.count())
    if num_cand == 0:
        return []
    results = await engine.analyse(board=board, limit=limit, multipv=num_cand, info=chess.engine.INFO_ALL)
    if not isinstance(results, list):
        results = [results]

    candidates = [r for r in results if r and r.pv]
    if not candidates:
        return []

    best_cp = _eval_to_rel_cp(candidates[0].score, board.turn)
    # Temperature & max cp drop scale smoothly with Elo (800..2600+)
    t_norm = max(0.0, min(1.0, (elo - 800) / 1800.0))
    temp = 175.0 * ((1.0 - t_norm) ** 1.6) + 8.0
    max_drop = int(340 * (1.0 - t_norm) + 45)

    # Obvious mate-in-1 / forced mate-in-2 should almost always be spotted above ~1400 Elo
    best_sc = candidates[0].score.pov(board.turn)
    if best_sc.is_mate() and best_sc.mate() is not None and 0 < best_sc.mate() <= 2 and elo >= 1400:
        max_drop = 0

    pool = []
    weights = []
    for idx, res in enumerate(candidates):
        cp = _eval_to_rel_cp(res.score, board.turn)
        drop = max(0, best_cp - cp)
        if idx > 0 and drop > max_drop:
            continue
        # Mild natural preference against weird edge-pawn moves unless clearly best
        mv = res.pv[0]
        natural_penalty = 0.0
        if idx > 0 and mv.from_square in (chess.A2, chess.H2, chess.A7, chess.H7) and board.fullmove_number < 14:
            natural_penalty = 20.0
        w = math.exp(-(drop + natural_penalty) / temp)
        pool.append(res)
        weights.append(w)

    if not pool:
        pool = [candidates[0]]
        weights = [1.0]

    picked = []
    remaining_pool = list(zip(pool, weights))
    for _ in range(min(multipv, len(remaining_pool))):
        total = sum(w for _, w in remaining_pool)
        r = random.random() * total
        acc = 0.0
        chosen_idx = 0
        for i, (_, w) in enumerate(remaining_pool):
            acc += w
            if acc >= r:
                chosen_idx = i
                break
        res, _ = remaining_pool.pop(chosen_idx)
        picked.append(_build_line_entry(board, res.pv[0], res.score, res.pv))
    return picked


def get_streamproof_overlay():
    global streamproof_overlay
    if streamproof_overlay is None:
        from streamproof_overlay import StreamproofOverlay
        streamproof_overlay = StreamproofOverlay()
    return streamproof_overlay


async def get_analyze_engine():
    global analyze_engine
    if analyze_engine is None:
        engine_path = settings.config.get("gui", "engine_path")
        _, analyze_engine = await chess.engine.popen_uci(engine_path)
    return analyze_engine


async def reset_analyze_engine():
    global analyze_engine, current_analyze_elo
    eng = analyze_engine
    analyze_engine = None
    current_analyze_elo = None
    if eng is not None:
        try:
            await asyncio.wait_for(eng.quit(), timeout=1.0)
        except Exception:
            pass


class HttpBridgeSession:
    def __init__(self, uid):
        self.uid = uid
        self.queue = asyncio.Queue()

    async def send(self, message):
        await self.queue.put(message)


def _http_response(status, content_type, body_bytes):
    headers = (
        f"HTTP/1.1 {status}\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Content-Length: {len(body_bytes)}\r\n"
        "Access-Control-Allow-Origin: *\r\n"
        "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n"
        "Access-Control-Allow-Headers: Content-Type\r\n"
        "Connection: close\r\n\r\n"
    ).encode("utf-8")
    return headers + body_bytes


async def handle_http_client(reader, writer):
    try:
        raw_head = await reader.readuntil(b"\r\n\r\n")
    except Exception:
        writer.close()
        return

    try:
        head_text = raw_head.decode("utf-8", errors="replace")
        lines = head_text.split("\r\n")
        request_line = lines[0].split(" ")
        if len(request_line) < 2:
            writer.close()
            return
        method, path = request_line[0], request_line[1].split("?")[0]

        content_length = 0
        for line in lines[1:]:
            if line.lower().startswith("content-length:"):
                content_length = int(line.split(":", 1)[1].strip())

        body = b""
        if content_length > 0:
            body = await reader.readexactly(content_length)

        if method == "OPTIONS":
            writer.write(_http_response("204 No Content", "text/plain", b""))
            await writer.drain()
            writer.close()
            return

        parts = [p for p in path.split("/") if p]
        action = parts[0] if len(parts) > 0 else ""
        uid = parts[1] if len(parts) > 1 else "default"
        game_uid = "/" + uid

        if method == "POST" and action == "connect":
            if game_uid in games:
                await cleanup(game_uid)
            session = HttpBridgeSession(uid)
            http_sessions[uid] = session
            print("HTTP bridge client connected", game_uid)
            await settings.send_settings(session)
            await initialize_engine_settings(session)
            writer.write(_http_response("200 OK", "application/json", b'{"ok":true}'))

        elif method == "POST" and action == "send":
            session = http_sessions.get(uid)
            if session is None:
                session = HttpBridgeSession(uid)
                http_sessions[uid] = session
            msg_text = body.decode("utf-8")
            asyncio.create_task(handle_message(msg_text, game_uid, session))
            writer.write(_http_response("200 OK", "application/json", b'{"ok":true}'))

        elif method == "GET" and action == "poll":
            session = http_sessions.get(uid)
            if session is None:
                writer.write(_http_response("404 Not Found", "application/json", b'{"messages":[]}'))
            else:
                messages = []
                try:
                    first = await asyncio.wait_for(session.queue.get(), timeout=15.0)
                    messages.append(first)
                    while not session.queue.empty():
                        messages.append(session.queue.get_nowait())
                except asyncio.TimeoutError:
                    pass
                payload = json.dumps({"messages": messages}).encode("utf-8")
                writer.write(_http_response("200 OK", "application/json", payload))

        elif method == "POST" and action == "analyze":
            global current_analyze_elo
            req = json.loads(body.decode("utf-8"))
            fen_str = req.get("fen", "")
            depth = max(1, min(22, int(req.get("depth", 12))))
            multipv = max(1, min(3, int(req.get("multipv", 2))))
            movetime = float(req.get("movetime", 0.45))
            elo = int(req.get("elo", 1700))
            streamproof = bool(req.get("streamproof", False))
            visible = bool(req.get("visible", True))
            board_rect = req.get("boardRect")
            playing_as = req.get("playingAs", "w")

            try:
                board = chess.Board(fen_str)
                board.castling_rights = board.clean_castling_rights()
                valid_board = board.is_valid()
            except Exception:
                valid_board = False
                board = None

            if not valid_board:
                payload = json.dumps({"ok": False, "invalid_fen": True, "lines": []}).encode("utf-8")
                writer.write(_http_response("200 OK", "application/json", payload))
            elif board.is_game_over():
                if streamproof:
                    get_streamproof_overlay().update_state(
                        visible=visible,
                        board_rect=board_rect,
                        playing_as=playing_as,
                        turn="w" if board.turn else "b",
                        elo=elo,
                        depth=depth,
                        lines=[],
                    )
                elif streamproof_overlay is not None:
                    streamproof_overlay.hide()
                payload = json.dumps({"ok": True, "fen": board.fen(), "turn": "w" if board.turn else "b", "lines": [], "game_over": True, "elo": elo}).encode("utf-8")
                writer.write(_http_response("200 OK", "application/json", payload))
            else:
                lines_out = []
                engine_failed = False
                async with analyze_lock:
                    try:
                        engine = await get_analyze_engine()
                        use_elo_limit = 0 < elo < 3190
                        if current_analyze_elo != 0:
                            await asyncio.wait_for(engine.configure({"UCI_LimitStrength": False}), timeout=1.5)
                            current_analyze_elo = 0

                        if use_elo_limit:
                            human_limit = chess.engine.Limit(depth=min(depth, 11), time=min(movetime, 0.30))
                            lines_out = await asyncio.wait_for(_pick_human_lines(board, engine, human_limit, elo, multipv), timeout=2.0)
                        else:
                            limit = chess.engine.Limit(depth=depth, time=movetime)
                            results = await asyncio.wait_for(
                                engine.analyse(board=board, limit=limit, multipv=multipv, info=chess.engine.INFO_ALL),
                                timeout=2.0,
                            )
                            if not isinstance(results, list):
                                results = [results]
                            for res in results:
                                if not res or not res.pv:
                                    continue
                                lines_out.append(_build_line_entry(board, res.pv[0], res.score, res.pv))
                    except Exception as eng_err:
                        print("[Analyze] Engine recovered after error:", eng_err)
                        await reset_analyze_engine()
                        engine_failed = True

                if engine_failed:
                    payload = json.dumps({"ok": False, "error": "engine_restarted", "lines": []}).encode("utf-8")
                    writer.write(_http_response("200 OK", "application/json", payload))
                else:
                    if streamproof:
                        print(f"[Analyze] elo={elo} streamproof=True visible={visible} rect={board_rect} moves={len(lines_out)}")
                        get_streamproof_overlay().update_state(
                            visible=visible,
                            board_rect=board_rect,
                            playing_as=playing_as,
                            turn="w" if board.turn else "b",
                            elo=elo,
                            depth=depth,
                            lines=lines_out,
                        )
                    elif streamproof_overlay is not None:
                        streamproof_overlay.hide()
                    payload = json.dumps({
                        "ok": True,
                        "fen": board.fen(),
                        "turn": "w" if board.turn else "b",
                        "lines": lines_out,
                        "game_over": False,
                    }).encode("utf-8")
                    writer.write(_http_response("200 OK", "application/json", payload))

        elif method == "POST" and action == "overlay":
            req = json.loads(body.decode("utf-8"))
            visible = bool(req.get("visible", False))
            board_rect = req.get("boardRect")
            if visible and board_rect:
                get_streamproof_overlay().update_rect_only(True, board_rect)
            elif streamproof_overlay is not None:
                streamproof_overlay.hide()
            writer.write(_http_response("200 OK", "application/json", b'{"ok":true}'))

        elif method == "POST" and action == "close":
            http_sessions.pop(uid, None)
            await cleanup(game_uid)
            writer.write(_http_response("200 OK", "application/json", b'{"ok":true}'))

        elif method == "GET" and action == "ChessBotPy.user.js":
            js_path = os.path.join("js", "ChessBotPy.user.js")
            if os.path.exists(js_path):
                with open(js_path, "rb") as f:
                    writer.write(_http_response("200 OK", "text/javascript; charset=utf-8", f.read()))
            else:
                writer.write(_http_response("404 Not Found", "text/plain", b"Not Found"))

        else:
            writer.write(_http_response("404 Not Found", "text/plain", b"Not Found"))

        await writer.drain()
    except Exception as err:
        import traceback
        print("HTTP bridge error:", err)
        traceback.print_exc()
    finally:
        try:
            writer.close()
        except Exception:
            pass


if __name__ == "__main__":
    # Global state
    games = {}

    try:
        eco.load_eco("eco")
    except Exception as err:
        print("Could not load eco files. Make sure there's an 'eco' folder in the root with these files: https://github.com/niklasf/eco")
        if DEBUG:
            print(err)

    start_server = websockets.serve(connection_handler, "127.0.0.1", 5678)
    start_http = asyncio.start_server(handle_http_client, "127.0.0.1", 5679)
    asyncio.get_event_loop().run_until_complete(start_server)
    asyncio.get_event_loop().run_until_complete(start_http)
    print("Waiting for connections (WS :5678, HTTP bridge :5679)...")
    asyncio.get_event_loop().run_forever()

    # Clean up
    voice.speech.endLoop()
    for game in games:
        if game.engine is not None:
            game.engine.quit()
