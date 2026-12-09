# Testowanie

Polecenia uruchamia się w katalogu głównym repozytorium, w aktywnym środowisku `venv`.

## Przygotowanie środowiska (świeży worktree)

Wymagany Python 3.12 (Windows). Środowisko `.venv` należy do jednego worktree i nie trafia do repozytorium; nie używa się go w innym worktree, bo instalacja w trybie `-e` wskazuje na źródła tego, w którym powstała.

PowerShell:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m playwright install chromium
```

Git Bash:

```bash
py -3.12 -m venv .venv
source .venv/Scripts/activate
python -m pip install -e ".[dev]"
python -m playwright install chromium
```

Instalacja pobiera pakiety z PyPI, a `playwright install` przeglądarkę Chromium do katalogu Playwright wspólnego dla wszystkich worktree (`%LOCALAPPDATA%\ms-playwright`; gotowej nie pobiera ponownie). Po zmianie zależności w `pyproject.toml` powtórz oba polecenia instalacji także w istniejącym środowisku. Bez aktywacji w poleceniach poniżej zamiast `python` stoi `.venv/Scripts/python.exe`.

`config.yaml` to konfiguracja komputera i nie należy do repozytorium (jest w `.gitignore`); repozytorium ma `config.example.yaml` z przykładowymi wartościami. W głównym checkoucie użytkownik tworzy `config.yaml` z przykładu i wpisuje własne wartości. Świeży worktree go nie ma: skopiuj go z głównego checkoutu do katalogu głównego worktree, np. `cp <główny checkout>/config.yaml .`. Testy czytają z niego tylko `engine.path` (testy z markerem `engine`), a „Próby” niżej prawdziwe `data_dir` i port.

Stockfisha wymagają testy z markerem `engine` oraz uruchomienie aplikacji: plik musi istnieć pod ścieżką `engine.path` z `config.yaml`. Testy bez tego markera nie potrzebują Stockfisha, tokenu Lichess, logowania Claude ani sieci: testy asystenta używają zastępczego klienta Claude'a.

## Full check

Wymaga Stockfisha i Chromium z Playwright (przygotowanie środowiska wyżej).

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

To uruchomienie użytkownika, na jego prawdziwych danych. Każde próbne uruchomienie (agenta, skryptu, ręczne sprawdzenie zmiany) idzie według „Próby” niżej.

Po starcie aplikacja pobiera partie konta `chess_com.username` z `api.chess.com` i sprawdza je dalej, dopóki działa (bez sekretu). Start pobiera też niekompletne miesiące zasięgu wyszukiwania pozycji (`position_search.days` albo zapisane „Dni wstecz”), czyli przy pustym `data_dir` wszystkie, więc partii do analizy w tle jest więcej niż z samego bieżącego miesiąca. Pierwszy start na `data_dir` sprzed dokładności chess.com (np. kopii danych) odczytuje też w tle z chess.com archiwa wszystkich miesięcy z partiami. Bez sieci startuje i działa na partiach z `data_dir/games`, a stan synchronizacji podaje błąd.

Zebrane partie bez analizy aplikacja analizuje od startu w tle na Stockfishu, a gotowe analizy starszych reguł kategorii i płytsze niż `games.analysis_depth` przelicza (przy dużym zbiorze przez wiele godzin); aby tego uniknąć przy próbach, użyj pustego `data_dir` albo ustaw w kopii konfiguracji `games.reanalyse_history: false` (przeliczanie wstrzymane; nowe partie nadal się analizują, a przełącznik na stronie Partie włącza je w locie). Klucz `games.reanalyse_history` jest wymagany: `config.yaml` bez niego się nie wczytuje. Teoria i nazwy wariantów tych partii wymagają sieci i tokenu jak niżej.

Statystyki pozycji spoza cache explorera wymagają sieci i tokenu w zmiennej środowiskowej `LICHESS_TOKEN`, odczytywanej przy starcie. Bez nich aplikacja startuje i działa na danych z cache.

Czat (`POST /api/chat`) i „Wyjaśnij plan” wymagają Claude Code zalogowanego na subskrypcję i sieci, a każde pytanie i każde nowe wyjaśnienie zużywa limit planu. Bez logowania aplikacja startuje, a oba zwracają zdarzenie `error`; zapisane wyjaśnienia są nadal widoczne.

### Próby

Prawdziwy katalog danych i port użytkownika to `data_dir` i `server.port` z `config.yaml` w katalogu głównym checkoutu (poza gitem). Każdy worktree ma jego kopię (przygotowanie środowiska wyżej), więc względne `--config config.yaml` w podprocesie z `cwd` ustawionym na worktree uruchamia aplikację na prawdziwych danych. Prawdziwy katalog danych wolno czytać i kopiować, nie wolno w nim niczego zapisywać.

Próba wymaga:

- kopii `config.yaml` poza repozytorium, podanej w `--config` ścieżką bezwzględną;
- `data_dir` w kopii: ścieżka bezwzględna poza prawdziwym katalogiem danych (nie on sam i nic w jego wnętrzu), np. pusty katalog albo kopia danych;
- `server.port` w kopii: inny niż port użytkownika. Adres próby ma ten port.

Warunki sprawdza się przed startem, w tym samym skrypcie, który startuje aplikację. Uruchamia go `python` ze środowiska tego worktree; w pierwszych dwóch przypisaniach wpisz własne ścieżki:

```python
import subprocess
import sys
from pathlib import Path

from chess_analysis.config import load_config

repository = Path("D:/ścieżka/do/worktree")
trial_config = Path("D:/ścieżka/poza/repozytorium/config.yaml")

user = load_config(repository / "config.yaml")
trial = load_config(trial_config)
if not trial_config.is_absolute() or trial_config.resolve().is_relative_to(repository.resolve()):
    sys.exit(f"--config: wymagana ścieżka bezwzględna poza repozytorium, jest {trial_config}")
if not trial.data_dir.is_absolute() or trial.data_dir.resolve().is_relative_to(user.data_dir.resolve()):
    sys.exit(f"data_dir: wymagana ścieżka bezwzględna poza {user.data_dir}, jest {trial.data_dir}")
if trial.server.port == user.server.port:
    sys.exit(f"server.port: {trial.server.port} to port użytkownika")

app = subprocess.Popen(
    [sys.executable, "-m", "chess_analysis", "--config", str(trial_config)], cwd=repository
)
```

### W Dockerze

Przed pierwszym uruchomieniem w świeżym klonie: skopiuj `config.example.yaml` do `config.yaml` i wpisz w nim co najmniej `chess_com.username` i `data_dir` (`engine.path` kontener zastępuje), a obok `compose.yaml` utwórz `.env` z `CHESS_DATA_DIR` równym `data_dir`; ten katalog musi istnieć. Bez `config.yaml` `docker compose up` kończy się błędem, bo compose montuje ten plik w kontenerze.

```
docker compose up -d --build --wait
```

Adres i zachowanie jak wyżej; opis w `docs/guide/installation-and-running.md`, „Running in Docker”. Polecenie bez zmiennych `CHESS_*` w środowisku i bez `-p` to uruchomienie użytkownika, na jego prawdziwych danych: `CHESS_DATA_DIR` bierze z pliku `.env` obok `compose.yaml` (poza gitem, w głównym checkoucie), a konfigurację z `config.yaml`. Bez `.env` i bez `CHESS_DATA_DIR` w środowisku (np. w worktree) `docker compose` kończy się błędem braku `CHESS_DATA_DIR`. Zmienne ze środowiska polecenia mają pierwszeństwo przed `.env`.

Próba w Dockerze wymaga:

- własnej nazwy projektu Compose (`-p`), innej niż `chess-analysis`, w każdym poleceniu `docker compose`;
- `CHESS_CONFIG`: kopia `config.yaml` poza repozytorium (ścieżka bezwzględna) z `server.port` innym niż port użytkownika i z `data_dir` równym `CHESS_DATA_DIR`: kontener nie startuje, gdy `data_dir` albo port w kopii różni się od `CHESS_DATA_DIR` albo `CHESS_PORT`;
- `CHESS_PORT`: ten sam port co w kopii;
- `CHESS_DATA_DIR`: ścieżka bezwzględna istniejącego katalogu poza prawdziwym katalogiem danych; w kontenerze `data_dir` z kopii jest zastąpiony ścieżką `/data`, pod którą ten katalog jest zamontowany;
- `LICHESS_TOKEN`: ustawiony w środowisku polecenia (pusty, gdy próba ma działać bez tokenu; bez zmiennej kontener nie startuje).

Start ze sprawdzeniem warunków, `python` ze środowiska worktree; w pierwszych czterech przypisaniach wpisz własne wartości:

```python
import os
import subprocess
import sys
from pathlib import Path

from chess_analysis.config import load_config

repository = Path("D:/ścieżka/do/worktree")
project = "nazwa-próby"
trial_config = Path("D:/ścieżka/poza/repozytorium/config.yaml")
trial_data = Path("D:/ścieżka/poza/repozytorium/dane")

user = load_config(repository / "config.yaml")
trial = load_config(trial_config)
if project == "chess-analysis":
    sys.exit("-p: chess-analysis to projekt użytkownika")
if not trial_config.is_absolute() or trial_config.resolve().is_relative_to(repository.resolve()):
    sys.exit(f"CHESS_CONFIG: wymagana ścieżka bezwzględna poza repozytorium, jest {trial_config}")
if not trial_data.is_dir() or not trial_data.is_absolute() or trial_data.resolve().is_relative_to(user.data_dir.resolve()):
    sys.exit(f"CHESS_DATA_DIR: wymagany katalog poza {user.data_dir}, jest {trial_data}")
if trial.server.port == user.server.port:
    sys.exit(f"server.port: {trial.server.port} to port użytkownika")
if trial.data_dir.resolve() != trial_data.resolve():
    sys.exit(f"data_dir w kopii: jest {trial.data_dir}, a ma być {trial_data}")

subprocess.run(
    ["docker", "compose", "-p", project, "up", "-d", "--build", "--wait"],
    cwd=repository,
    env=os.environ
    | {
        "CHESS_CONFIG": str(trial_config),
        "CHESS_DATA_DIR": str(trial_data),
        "CHESS_PORT": str(trial.server.port),
        "LICHESS_TOKEN": os.environ.get("LICHESS_TOKEN", ""),
    },
    check=True,
)
```

Po próbie, z tymi samymi zmiennymi `CHESS_*` i `LICHESS_TOKEN`: `docker compose -p <nazwa> down --volumes --rmi local`. Polecenie `docker compose config` wypisuje `LICHESS_TOKEN` jawnie; nie uruchamiaj go tam, gdzie wynik trafia do logu.

### Rozszerzenie Chrome

Rozszerzenie (`browser_extension/`) ma w `pytest` dwa pliki testów:

- `tests/test_browser_extension.py`: manifest (dokładny zbiór pól i uprawnień, `matches` skryptu treści, proces tła, identyfikator z klucza). Nie potrzebuje przeglądarki.
- `tests/test_extension_game_in_progress.py`: odczyt listy ruchów na próbkach stron i wysyłanie przez proces tła, w Chromium z Playwright; `chrome` i `fetch` podstawia test, a każde żądanie strony obsługuje on sam (bez sieci). Bez Playwright w tym samym Pythonie co `pytest` albo bez jego Chromium te testy kończą się błędem, a nie pominięciem.

Playwright należy do zależności deweloperskich, a Chromium instaluje przygotowanie środowiska wyżej. Same testy odczytu:

```
python -m pytest tests/test_extension_game_in_progress.py
```

Gałęzie okienka i działanie załadowanego rozszerzenia sprawdza się w Chromium z Playwright, w skrypcie poza repozytorium.

- **Bez widocznego okna:** próba rozszerzenia działa bezgłowo. Rozszerzenia działają tylko w nowym trybie bezgłowym, więc `launch_persistent_context(..., headless=False, args=["--headless=new", ...])`, a nie `headless=True` (to stary tryb, bez rozszerzeń).
- **Ładowanie:** Chromium z Playwright (nie Chrome użytkownika: „branded” Chrome ignoruje `--load-extension` od wersji 137), `ignore_default_args=["--disable-extensions"]`, `--disable-extensions-except=<katalog>` i `--load-extension=<katalog>` z katalogiem `browser_extension/`. Identyfikator to `ehgbdjmpihoglalecefjpjipgpchpdji`, więc strony rozszerzenia mają adres `chrome-extension://ehgbdjmpihoglalecefjpjipgpchpdji/popup.html` i `.../options.html`.
- **Adres aplikacji próby:** zapisuje się go w opcjach rozszerzenia, jak robi to użytkownik (pole „Adres aplikacji” na stronie opcji), albo ze strony rozszerzenia: `chrome.storage.local.set({appAddress: "http://127.0.0.1:<port próby>"})`. Port jest portem aplikacji z „Prób” wyżej albo zastępczego serwera.
- **Czego bezgłowa próba nie obejmuje:** przeglądarka bez okna nie ma paska ani skrótów, więc nie da się wywołać akcji ikony i nadać `activeTab`. Okienko otwiera się wtedy jako karta rozszerzenia (`popup.html`), a odpowiedź `chrome.tabs.query({active: true})` podstawia skrypt próby; reszta (storage, `fetch`, `tabs.query` po adresie, `tabs.update`, `tabs.create`) jest prawdziwa. Że prawdziwa akcja daje okienku adres karty, sprawdził T1 w Chromium z oknem i potwierdza S3 w Chrome użytkownika. Karty otwarte przez rozszerzenie nie są w `context.pages` Playwright; ich adresy czyta się z `http://127.0.0.1:<port debugowania>/json` (`--remote-debugging-port`).
- **Ruchy partii w toku (skrypt treści i proces tła):** skrypt treści działa tylko pod `matches` z manifestu, więc zapisaną stronę z `tests/data/chess_com_page_move_list/` podaje się pod adresem chess.com: `context.route("https://www.chess.com/**", lambda route: route.fulfill(content_type="text/html; charset=utf-8", body=<strona>))`, potem `page.goto("https://www.chess.com/game/<numer>")`. Do chess.com nic nie wychodzi. Próbki są zapisane po końcu partii i nic nie wysyłają; „użytkownik gra” to `live_game_finished.html` bez elementu `button.tabs-close`. Kolejny ruch skrypt próby dopisuje na końcu `wc-simple-move-list`: `<div class="main-line-ply" data-node="0-<i>"><span class="node-highlight-content">h6</span></div>`, gdzie `<i>` to liczba dotychczasowych półruchów, a ruch jest legalny (inaczej aplikacja odpowiada 422).
- **Co przyszło do aplikacji:** żądań procesu tła nie widać w zdarzeniach sieciowych Playwright. Sprawdza się je po stronie serwera: `POST /api/games/in-progress` z `Origin` rozszerzenia i odpowiedź 204, a `GET /api/games` bez nowej partii. 204 wymaga `engine.prepare_games_in_progress: true` w kopii konfiguracji próby: `config.example.yaml` ma `false`, a wtedy trasa odpowiada 404. Po zmianie plików rozszerzenia przeładuj je (`chrome://extensions`) i odśwież otwarte karty chess.com.

## Known failures

brak
