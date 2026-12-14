import threading
import time
from contextvars import ContextVar

PHASES = {
    "lecture":      (0, 10, "Lecture du document"),
    "segmentation": (10, 40, "Découpage en sections"),
    "generation":   (40, 100, "Génération des questions"),
}


class GenerationTracker:
    """Compteur partagé par tous les threads d'une même génération."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started_at = time.monotonic()
        self.prompt_tokens = 0
        self.output_tokens = 0
        self.calls = 0
        self._phase = "lecture"
        self._done = 0
        self._total = 0

    def record_usage(self, prompt_tokens: int | None, output_tokens: int | None) -> None:
        with self._lock:
            self.calls += 1
            self.prompt_tokens += prompt_tokens or 0
            self.output_tokens += output_tokens or 0

    def start_phase(self, phase: str, total: int = 0) -> None:
        with self._lock:
            self._phase = phase
            self._done = 0
            self._total = max(0, total)

    def advance(self) -> None:
        with self._lock:
            if self._done < self._total:
                self._done += 1

    def snapshot(self) -> dict:
        """État courant, prêt à afficher."""
        with self._lock:
            start, end, label = PHASES.get(self._phase, (0, 100, ""))
            ratio = self._done / self._total if self._total else 0.0
            return {
                "percent": int(start + (end - start) * ratio),
                "label": label,
                "done": self._done,
                "total": self._total,
                "prompt_tokens": self.prompt_tokens,
                "output_tokens": self.output_tokens,
                "total_tokens": self.prompt_tokens + self.output_tokens,
                "calls": self.calls,
                "elapsed_s": time.monotonic() - self._started_at,
            }


_current_tracker: ContextVar[GenerationTracker | None] = ContextVar(
    "generation_tracker", default=None
)


def run_tracked(tracker: GenerationTracker, func, *args, **kwargs):
    """Exécute func avec ce compteur actif (à lancer dans le thread de génération)."""
    token = _current_tracker.set(tracker)
    try:
        return func(*args, **kwargs)
    finally:
        _current_tracker.reset(token)


def record_usage(prompt_tokens: int | None, output_tokens: int | None) -> None:
    tracker = _current_tracker.get()
    if tracker is not None:
        tracker.record_usage(prompt_tokens, output_tokens)


def start_phase(phase: str, total: int = 0) -> None:
    tracker = _current_tracker.get()
    if tracker is not None:
        tracker.start_phase(phase, total)


def advance() -> None:
    tracker = _current_tracker.get()
    if tracker is not None:
        tracker.advance()
