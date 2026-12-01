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

To uruchomienie użytkownika, na jego prawdziwych danych. Każde próbne uruchomienie (agenta, skryptu, ręczne sprawdzenie zmiany) idzie według „Próby” niżej.

Po starcie aplikacja pobiera partie konta `chess_com.username` z `api.chess.com` i sprawdza je dalej, dopóki działa (bez sekretu). Start pobiera też niekompletne miesiące zasięgu wyszukiwania pozycji (`position_search.days` albo zapisane „Dni wstecz”), czyli przy pustym `data_dir` wszystkie, więc partii do analizy w tle jest więcej niż z samego bieżącego miesiąca. Bez sieci startuje i działa na partiach z `data_dir/games`, a stan synchronizacji podaje błąd.

Zebrane partie bez analizy aplikacja analizuje od startu w tle na Stockfishu, a gotowe analizy starszych reguł kategorii przelicza (przy dużym zbiorze przez wiele godzin); aby tego uniknąć przy próbach, użyj pustego `data_dir`. Teoria i nazwy wariantów tych partii wymagają sieci i tokenu jak niżej.

Statystyki pozycji spoza cache explorera wymagają sieci i tokenu w zmiennej środowiskowej `LICHESS_TOKEN`, odczytywanej przy starcie. Bez nich aplikacja startuje i działa na danych z cache.

Czat (`POST /api/chat`) i „Wyjaśnij plan” wymagają Claude Code zalogowanego na subskrypcję i sieci, a każde pytanie i każde nowe wyjaśnienie zużywa limit planu. Bez logowania aplikacja startuje, a oba zwracają zdarzenie `error`; zapisane wyjaśnienia są nadal widoczne.

### Próby

Prawdziwy katalog danych i port użytkownika to `data_dir` i `server.port` z `config.yaml` w repozytorium. Każdy worktree ma ten plik, więc względne `--config config.yaml` w podprocesie z `cwd` ustawionym na worktree uruchamia aplikację na prawdziwych danych. Prawdziwy katalog danych wolno czytać i kopiować, nie wolno w nim niczego zapisywać.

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

## Known failures

brak
