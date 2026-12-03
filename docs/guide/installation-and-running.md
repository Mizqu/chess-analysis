# Installation and running

Requirements, installation and the start commands are in the [README](../../README.md#requirements). This page describes the local server and running the app in Docker.

## Local server

The server listens only on `127.0.0.1` and rejects requests with a foreign `Host` or `Origin` header.

## Running in Docker

On this computer, in the repository directory. Before the first start:

1. Copy `config.example.yaml` to `config.yaml` (your local file, which git ignores) and set at least `chess_com.username` (your chess.com account) and `data_dir` (a directory outside the repository) in it. The container replaces `engine.path` with its own Stockfish, so that key can stay as in the example. Without `config.yaml`, `docker compose up` fails, because compose mounts that file into the container.
2. Create the data directory if it does not exist yet: compose does not create it.
3. Create a `.env` file next to `compose.yaml` (git ignores it) with the same data directory as `data_dir` in `config.yaml`:

```
CHESS_DATA_DIR=C:/chess-analysis-data
```

Then:

```powershell
docker compose up -d --build --wait
```

Then open `http://127.0.0.1:8765`. The first image build downloads packages and Stockfish. `--wait` ends the command only once the app responds, and if the container stops (e.g. because of a configuration error), it ends the command with an error. `docker compose logs -f` shows the log, and `docker compose down` stops the app. If not stopped, it starts together with Docker Desktop.

Logging in for chat and explanations is done once, with the container running; the command gives an address to open in the browser:

```powershell
docker compose exec app claude auth login
```

The login is kept in the `chess-analysis_claude-login` volume and is independent of the Claude Code installed in Windows. `docker compose down --volumes` removes it. The chat message about a missing login mentions the `claude` command and `/login`; in Docker, use the command above instead.

- **Configuration:** the container reads the same `config.yaml` and overrides only `data_dir` (the directory `CHESS_DATA_DIR` from `.env`) and `engine.path` (Stockfish 19 for Linux) in it. After changing `config.yaml`: `docker compose up -d --force-recreate --wait`. `data_dir` is also in `.env` (`CHESS_DATA_DIR`) and `server.port` in `compose.yaml` (`CHESS_PORT`, 8765 unless set); the container does not start when either of these values differs from `config.yaml`, and `docker compose logs` says which one. After changing one of them, correct the other file and run the same command.
- **Update:** after a code change, run `docker compose up -d --build --wait` again.
- **`LICHESS_TOKEN`:** the container gets the value from the environment variable of the window in which `docker compose up` runs. Without it the container does not start (`up --wait` ends with an error, and `docker compose logs` says why), instead of silently running without a token; the other commands (`logs`, `down`, `exec`) do not need the variable. To start without a token deliberately: add the line `LICHESS_TOKEN=` to the `.env` file. Docker stores the value in the container settings (it is visible in `docker inspect` and `docker compose config`), not in the image.
- **One run at a time:** before starting in Docker, stop the app started without it, and vice versa, because both work on the same data.
- **Network:** the port is published only on the computer's `127.0.0.1`. Inside the container, `docker/start.py` forwards connections to the server, which still listens on the loopback interface.
