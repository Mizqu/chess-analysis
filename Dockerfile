FROM python:3.12-slim AS stockfish
# Ta sama wersja co na Windows: cache silnika w data_dir należy do jednej wersji Stockfisha.
ADD https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-linux-x86-64-universal.tar.gz /tmp/stockfish.tar.gz
RUN tar -xzf /tmp/stockfish.tar.gz -C /tmp stockfish/stockfish-linux-x86-64-universal

FROM python:3.12-slim

RUN apt-get update \
    && apt-get install --yes --no-install-recommends socat tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY --from=stockfish /tmp/stockfish/stockfish-linux-x86-64-universal /usr/local/bin/stockfish

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY docker ./docker

# Claude Code z paczki claude-agent-sdk, pod nazwą `claude` do logowania w kontenerze.
RUN ln -s "$(python -c 'import claude_agent_sdk, pathlib; print(pathlib.Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude")')" /usr/local/bin/claude

# /claude trzyma logowanie Claude Code; wolumen przejmuje właściciela katalogu z obrazu.
RUN useradd --create-home --uid 1000 chess \
    && mkdir /claude \
    && chown chess:chess /claude
ENV CLAUDE_CONFIG_DIR=/claude
USER chess

CMD ["python", "docker/start.py"]
