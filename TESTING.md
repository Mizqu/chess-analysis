# Testowanie

Polecenia uruchamia się w katalogu głównym repozytorium, w aktywnym środowisku `venv`.

## Przygotowanie środowiska (świeży worktree)

Wymagany Python 3.12 (Windows). Środowisko `.venv` należy do jednego worktree i nie trafia do repozytorium; nie używa się go w innym worktree, bo instalacja w trybie `-e` wskazuje na źródła tego, w którym powstała.

PowerShell:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

Git Bash:

```bash
py -3.12 -m venv .venv
source .venv/Scripts/activate
python -m pip install -e ".[dev]"
```

Instalacja pobiera pakiety z PyPI. Po zmianie zależności w `pyproject.toml` powtórz polecenie `pip install` także w istniejącym środowisku. Bez aktywacji w poleceniach poniżej zamiast `python` stoi `.venv/Scripts/python.exe`.

Stockfisha wymagają testy z markerem `engine` oraz uruchomienie aplikacji: plik musi istnieć pod ścieżką `engine.path` z `config.yaml`. Testy bez tego markera nie potrzebują Stockfisha, tokenu Lichess, logowania Claude ani sieci: testy asystenta używają zastępczego klienta Claude'a.

## Wave check

```
python -m pytest -m "not engine"
```

## Full check

Wymaga Stockfisha.

```
python -m pytest
```

## Targeted tests

```
python -m pytest tests/<plik>
```

## Running the app

```
python -m chess_analysis --config config.yaml
```

Adres: `http://127.0.0.1:8765`

Po starcie aplikacja pobiera partie konta `chess_com.username` z `api.chess.com` i sprawdza je dalej, dopóki działa (bez sekretu). Bez sieci startuje i działa na partiach z `data_dir/games`, a stan synchronizacji podaje błąd.

Zebrane partie bez analizy aplikacja analizuje od startu w tle na Stockfishu (przy dużym zbiorze przez wiele godzin); aby tego uniknąć przy próbach, użyj pustego `data_dir`. Teoria i nazwy wariantów tych partii wymagają sieci i tokenu jak niżej.

Statystyki pozycji spoza cache explorera wymagają sieci i tokenu w zmiennej środowiskowej `LICHESS_TOKEN`, odczytywanej przy starcie. Bez nich aplikacja startuje i działa na danych z cache.

Czat (`POST /api/chat`) i „Wyjaśnij plan” wymagają Claude Code zalogowanego na subskrypcję i sieci, a każde pytanie i każde nowe wyjaśnienie zużywa limit planu. Bez logowania aplikacja startuje, a oba zwracają zdarzenie `error`; zapisane wyjaśnienia są nadal widoczne.

Port pochodzi z `server.port`. Aby uruchomić aplikację z innym portem lub pustym katalogiem danych, skopiuj `config.yaml` poza repozytorium, zmień `server.port` lub `data_dir` i podaj kopię w `--config`.

## Known failures

brak
