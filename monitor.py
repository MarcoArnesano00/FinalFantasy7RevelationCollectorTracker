#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Monitor Multi-Store + Cloud 24/7 + Bot Telegram Interattivo
Target: Final Fantasy VII Revelation - Collector's Edition (PS5)

Architettura verificata sugli store reali:
- Square Enix Store (IT, EU, FR, DE): interrogazione diretta BigCommerce Storefront GraphQL
  (`POST /graphql`) con controllo `isPurchasable`, `inventory.isInStock` e scorte `availableToSell`
  sulla combinazione esatta Piattaforma = PS5 + Edizione = Collector's Edition (con fallback AJAX/HTML).
- Controlli paralleli a 2 livelli (Tier 1: Square Enix ogni ~20s; Tier 2: 9 retailer ogni N cicli)
  così i siti lenti non ritardano mai i drop sullo store ufficiale.
- Avviso Telegram + apertura Browser immediati (0s di attesa su suoni/popup Windows).
- Sicuro per `pythonw.exe` (background Windows), mutex anti-doppia istanza e gestione HTTP 409 Telegram.
"""

from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import ctypes
import datetime as dt
import html as html_lib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import random
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from bs4 import BeautifulSoup, Tag

# Configura UTF-8 su console Windows (evita crash UnicodeEncodeError con emoji/simboli)
if getattr(sys, "stdout", None) is not None and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if getattr(sys, "stderr", None) is not None and hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

try:
    import colorama
    from colorama import Fore, Style

    if getattr(sys, "stdout", None) is not None:
        colorama.init(autoreset=True)
    else:
        raise ImportError("Windowless mode (pythonw)")
except ImportError:  # pragma: no cover

    class _DummyColor:
        def __getattr__(self, _: str) -> str:
            return ""

    Fore = Style = _DummyColor()  # type: ignore

try:
    from curl_cffi import requests as curl_requests

    HAS_CURL_CFFI = True
except ImportError:  # pragma: no cover
    HAS_CURL_CFFI = False

import requests

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = BASE_DIR / "config.json"
LOG_FILE_PATH = BASE_DIR / "monitor.log"

USER_AGENTS = [
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0"
    ),
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) "
        "Gecko/20100101 Firefox/132.0"
    ),
]

# Pulsanti di acquisto / preordine attivi (IT / EN / FR / DE / ES)
IN_STOCK_BUTTON_PATTERNS = [
    r"\bpreordina\b",
    r"\bpre-ordina\b",
    r"\bprenota(?:\s+ora)?\b",
    r"\baggiungi al carrello\b",
    r"\bacquista ora\b",
    r"\bacquista\b",
    r"\bcompra ora\b",
    r"\bpre-order(?:\s+now)?\b",
    r"\badd to cart\b",
    r"\badd to basket\b",
    r"\bbuy now\b",
    r"\bprécommander(?:\s+maintenant)?\b",
    r"\bprecommander(?:\s+maintenant)?\b",
    r"\bajouter au panier\b",
    r"\bjetzt vorbestellen\b",
    r"\bvorbestellen\b",
    r"\bin den warenkorb\b",
    r"\bjetzt kaufen\b",
    r"\breservar(?:\s+ahora)?\b",
    r"\bañadir a la cesta\b",
    r"\bañadir al carrito\b",
    r"\bcomprar ahora\b",
]

# Indicatori di esaurito / lista d'attesa (IT / EN / FR / DE / ES)
OUT_OF_STOCK_PATTERNS = [
    r"\btemporaneamente non disponibile\b",
    r"\bnon è al momento disponibile\b",
    r"\bnon disponibile\b",
    r"\battualmente non disponibile\b",
    r"\bnon acquistabile\b",
    r"\besaurit[oaie]\b",
    r"\bprodotto esaurito\b",
    r"\blista d['’]attesa\b",
    r"\biscriviti alla lista d['’]attesa\b",
    r"\bavvisami\b",
    r"\bout of stock\b",
    r"\bsold[\s-]out\b",
    r"\bwaiting list\b",
    r"\bjoin waiting list\b",
    r"\bnotify me\b",
    r"\bunavailable\b",
    r"\bcurrently unavailable\b",
    r"\btemporarily unavailable\b",
    r"\bmomentanément indisponible\b",
    r"\bliste d['’]attente\b",
    r"\brupture de stock\b",
    r"\bindisponible\b",
    r"\bépuisé\b",
    r"\bepuise\b",
    r"\bwarteliste\b",
    r"\bnicht auf lager\b",
    r"\bderzeit nicht verfügbar\b",
    r"\bzurzeit nicht verfügbar\b",
    r"\baktuell nicht verfügbar\b",
    r"\bvorübergehend nicht verfügbar\b",
    r"\bnicht lieferbar\b",
    r"\bausverkauft\b",
    r"\bagotad[oa]\b",
    r"\bno disponible\b",
    r"\btemporalmente no disponible\b",
    r"\blista de espera\b",
]

# Parole da escludere nei risultati di ricerca dei retailer (evita guide, vinili, colonne sonore, custodie)
EXCLUDED_ITEM_PATTERNS = [
    r"\bsoundtrack\b",
    r"\bcolonna sonora\b",
    r"\bvinyl\b",
    r"\bvinile\b",
    r"\bguida ufficiale\b",
    r"\bstrategy guide\b",
    r"\bcover\b",
    r"\bcustodia\b",
    r"\bt-shirt\b",
    r"\bmaglietta\b",
    r"\bpeluche\b",
    r"\bplush\b",
]

CAPTCHA_PATTERNS = [
    r"validatecaptcha",
    r"api-services-support@amazon",
    r"inserisci i caratteri visualizzati",
    r"enter the characters you see below",
    r"geben sie die zeichen unten ein",
    r"saisissez les caractères que vous voyez",
    r"cf-chl-bypass",
    r"just a moment\.\.\.",
]

SCHEMA_IN_STOCK_VALUES = {
    "instock",
    "preorder",
    "presale",
    "limitedavailability",
    "onlineonly",
}

SCHEMA_OUT_OF_STOCK_VALUES = {
    "outofstock",
    "soldout",
    "discontinued",
    "backorder",
}

DEFAULT_GAME_KEYWORDS = [
    "final fantasy vii revelation",
    "final fantasy 7 revelation",
    "ff vii revelation",
    "ff7 revelation",
]

DEFAULT_TARGET_KEYWORDS = [
    "collector's edition",
    "collector edition",
    "collector",
]

DEFAULT_PLATFORM_KEYWORDS = [
    "ps5",
    "playstation 5",
    "playstation®5",
]

DEFAULT_MAX_PRICE_EUR = 450.0

CURRENCY_TO_EUR_RATE = {
    "EUR": 1.0,
    "€": 1.0,
    "GBP": 1.19,
    "£": 1.19,
    "USD": 0.93,
    "$": 0.93,
    "US$": 0.93,
}

DEFAULT_STORES: List[Dict[str, Any]] = [
    {
        "id": "sqex_it",
        "name": "Square Enix Store (Italia)",
        "url": "https://it.store.square-enix-games.com/final-fantasy-vii-revelation",
        "type": "square_enix",
        "priority": "high",
        "enabled": True,
    },
    {
        "id": "sqex_eu",
        "name": "Square Enix Store (EU)",
        "url": "https://eu.store.square-enix-games.com/final-fantasy-vii-revelation",
        "type": "square_enix",
        "priority": "high",
        "enabled": True,
    },
    {
        "id": "sqex_fr",
        "name": "Square Enix Store (Francia)",
        "url": "https://fr.store.square-enix-games.com/final-fantasy-vii-revelation",
        "type": "square_enix",
        "priority": "high",
        "enabled": True,
    },
    {
        "id": "sqex_de",
        "name": "Square Enix Store (Germania)",
        "url": "https://de.store.square-enix-games.com/final-fantasy-vii-revelation",
        "type": "square_enix",
        "priority": "high",
        "enabled": True,
    },
    {
        "id": "sqex_es",
        "name": "Square Enix Store (Spagna)",
        "url": "https://es.store.square-enix-games.com/final-fantasy-vii-revelation",
        "type": "square_enix",
        "priority": "high",
        "enabled": True,
    },
    {
        "id": "sqex_gb",
        "name": "Square Enix Store (UK)",
        "url": "https://gb.store.square-enix-games.com/final-fantasy-vii-revelation",
        "type": "square_enix",
        "priority": "high",
        "enabled": True,
    },
    {
        "id": "amazon_it",
        "name": "Amazon Italia (PS5 Collector)",
        "url": "https://www.amazon.it/s?k=%22Final+Fantasy+VII+Revelation%22+Collector+PS5&i=videogames",
        "type": "search_page",
        "priority": "normal",
        "enabled": True,
    },
    {
        "id": "amazon_fr",
        "name": "Amazon Francia (Spedisce in IT)",
        "url": "https://www.amazon.fr/s?k=%22Final+Fantasy+VII+Revelation%22+Collector+PS5&i=videogames",
        "type": "search_page",
        "priority": "normal",
        "enabled": True,
    },
    {
        "id": "amazon_de",
        "name": "Amazon Germania (Spedisce in IT)",
        "url": "https://www.amazon.de/s?k=%22Final+Fantasy+VII+Revelation%22+Collector+PS5&i=videogames",
        "type": "search_page",
        "priority": "normal",
        "enabled": True,
    },
    {
        "id": "amazon_es",
        "name": "Amazon Spagna (Spedisce in IT)",
        "url": "https://www.amazon.es/s?k=%22Final+Fantasy+VII+Revelation%22+Collector+PS5&i=videogames",
        "type": "search_page",
        "priority": "normal",
        "enabled": True,
    },
    {
        "id": "gamesandmovies_it",
        "name": "GamesAndMovies (Semprini)",
        "url": "https://www.gamesandmovies.it/?s=Final+Fantasy+VII+Revelation+Collector+PS5&post_type=product",
        "type": "search_page",
        "priority": "normal",
        "enabled": True,
    },
    {
        "id": "playasia",
        "name": "Play-Asia (Multi-Language Import)",
        "url": "https://www.play-asia.com/search/Final+Fantasy+VII+Revelation+Collector+PS5",
        "type": "search_page",
        "priority": "normal",
        "enabled": True,
    },
    {
        "id": "coolshop_de",
        "name": "Coolshop Europa",
        "url": "https://www.coolshop.de/s/?q=Final+Fantasy+VII+Revelation+Collector+PS5",
        "type": "search_page",
        "priority": "normal",
        "enabled": True,
    },
    {
        "id": "mbreseller_it",
        "name": "MBReseller Italia (Max 450€)",
        "url": "https://www.mbreseller.com/?s=Final+Fantasy+VII+Revelation+Collector+PS5&post_type=product",
        "type": "search_page",
        "priority": "normal",
        "enabled": True,
    },
]

BIGCOMMERCE_VARIANTS_GRAPHQL_QUERY = """
query ProductVariantsById($productId: Int!) {
  allVariants: site {
    product(entityId: $productId) {
      entityId
      name
      variants(first: 50) {
        edges {
          node {
            entityId
            sku
            purchasable: isPurchasable
            inventory {
              isInStock
              aggregated {
                availableToSell
                warningLevel
              }
            }
            prices(includeTax: true) {
              price {
                currencyCode
                value
              }
            }
            options {
              edges {
                node {
                  entityId
                  displayName
                  values {
                    edges {
                      node {
                        entityId
                        label
                      }
                    }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
"""

BIGCOMMERCE_ROUTE_GRAPHQL_QUERY = """
query ProductVariantsByPath($path: String!) {
  site {
    route(path: $path) {
      node {
        __typename
        ... on Product {
          entityId
          name
          variants(first: 50) {
            edges {
              node {
                entityId
                sku
                purchasable: isPurchasable
                inventory {
                  isInStock
                  aggregated {
                    availableToSell
                    warningLevel
                  }
                }
                prices(includeTax: true) {
                  price {
                    currencyCode
                    value
                  }
                }
                options {
                  edges {
                    node {
                      entityId
                      displayName
                      values {
                        edges {
                          node {
                            entityId
                            label
                          }
                        }
                      }
                    }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
"""


def safe_print(msg: str = "") -> None:
    """Stampa sicura anche quando lanciato con pythonw.exe (sys.stdout is None) o codifica limitata."""
    out = getattr(sys, "stdout", None)
    if out is None:
        return
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        try:
            clean = msg.encode("ascii", errors="replace").decode("ascii")
            print(clean, flush=True)
        except Exception:
            pass
    except Exception:
        pass


@dataclass
class CheckResult:
    available: bool
    status_label: str
    reason: str
    target_url: str
    store_name: str = "Square Enix Store (Italia)"
    store_id: str = "sqex_it"
    http_status: int = 200
    edition_name: str = "Collector's Edition PS5"
    price: Optional[str] = None
    stock_qty: Optional[int] = None
    sku: Optional[str] = None
    add_to_cart_url: Optional[str] = None
    early_warnings: List[str] = field(default_factory=list)
    follow_up_urls: List[str] = field(default_factory=list)
    checked_at: str = field(
        default_factory=lambda: dt.datetime.now().strftime("%H:%M:%S")
    )


@dataclass
class BigCommerceVariantSelection:
    """Rappresenta gli ID attributo su Square Enix Store (es. Piattaforma=PS5 + Edizione=Collector's Edition)."""

    product_id: str
    csrf_token: Optional[str]
    platform_attr_name: Optional[str]
    platform_value_id: Optional[str]
    platform_label: Optional[str]
    edition_attr_name: str
    edition_value_id: str
    edition_label: str
    option_is_disabled_in_html: bool = False


@dataclass
class GraphQLAuthCacheEntry:
    token: str
    product_id: Optional[int]
    expires_at: float


class MonitorState:
    """Stato condiviso per il Bot Telegram interattivo, Autodiagnosi e Dashboard Cloud."""

    def __init__(self) -> None:
        self.started_at = dt.datetime.now()
        self.total_cycles = 0
        self.last_cycle_time: Optional[str] = None
        self.latest_results: Dict[str, CheckResult] = {}
        self.graphql_cache: Dict[str, GraphQLAuthCacheEntry] = {}
        self.consecutive_errors: Dict[str, int] = {}
        self.health_alerted: Dict[str, bool] = {}
        self.early_warning_last_sent: Dict[str, float] = {}
        self.active_early_warnings: Dict[str, set] = {}
        self.telegram_configured: bool = False
        self.telegram_startup_sent: bool = False
        self.telegram_last_error: Optional[str] = None
        self.lock = threading.Lock()

    def update_result(self, res: CheckResult) -> Tuple[int, bool]:
        """Aggiorna risultato e contatore errori consecutivi; ritorna (consecutive_errs, just_recovered)."""
        with self.lock:
            self.latest_results[res.store_id] = res
            self.last_cycle_time = dt.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
            if res.http_status >= 400:
                errs = self.consecutive_errors.get(res.store_id, 0) + 1
                self.consecutive_errors[res.store_id] = errs
                return errs, False
            was_alerted = self.health_alerted.get(res.store_id, False)
            self.consecutive_errors[res.store_id] = 0
            if was_alerted:
                self.health_alerted[res.store_id] = False
                return 0, True
            return 0, False

    def mark_health_alerted(self, store_id: str) -> bool:
        """Segna uno store come già segnalato per errore; ritorna True solo la prima volta."""
        with self.lock:
            if self.health_alerted.get(store_id, False):
                return False
            self.health_alerted[store_id] = True
            return True

    def detect_new_early_warnings(
        self,
        store_id: str,
        current_warnings: List[str],
        is_baseline: bool = False,
        cooldown_seconds: int = 1800,
    ) -> List[str]:
        """
        Rileva SOLO le varianti passate davvero da 0 -> disponibile rispetto al ciclo precedente
        (evita falsi avvisi ripetuti su varianti estere già stabilmente in stock al boot).
        """
        keyed = {w.split("(")[0].strip(): w for w in current_warnings}
        current_keys = set(keyed.keys())
        now = time.time()
        with self.lock:
            if is_baseline or store_id not in self.active_early_warnings:
                self.active_early_warnings[store_id] = current_keys
                return []
            prev_keys = self.active_early_warnings.get(store_id, set())
            self.active_early_warnings[store_id] = current_keys
            newly_added = current_keys - prev_keys
            to_notify: List[str] = []
            for k in sorted(newly_added):
                cd_key = f"{store_id}|{k}"
                last = self.early_warning_last_sent.get(cd_key, 0.0)
                if now - last >= cooldown_seconds:
                    self.early_warning_last_sent[cd_key] = now
                    to_notify.append(keyed[k])
            return to_notify

    def increment_cycle(self) -> int:
        with self.lock:
            self.total_cycles += 1
            return self.total_cycles

    def get_graphql_cache(self, origin: str, url: str) -> Optional[GraphQLAuthCacheEntry]:
        key = f"{origin}|{url}"
        with self.lock:
            entry = self.graphql_cache.get(key)
            if entry and time.time() < (entry.expires_at - 60):
                return entry
            return None

    def set_graphql_cache(
        self, origin: str, url: str, token: str, product_id: Optional[int], expires_at: float
    ) -> None:
        key = f"{origin}|{url}"
        with self.lock:
            self.graphql_cache[key] = GraphQLAuthCacheEntry(
                token=token, product_id=product_id, expires_at=expires_at
            )

    def invalidate_graphql_cache(self, origin: str, url: str) -> None:
        key = f"{origin}|{url}"
        with self.lock:
            self.graphql_cache.pop(key, None)

    def uptime_str(self) -> str:
        delta = dt.datetime.now() - self.started_at
        total_sec = int(delta.total_seconds())
        hours, rem = divmod(total_sec, 3600)
        minutes, seconds = divmod(rem, 60)
        return f"{hours}h {minutes}m {seconds}s"


GLOBAL_STATE = MonitorState()
_WINDOWS_MUTEX_HANDLE: Any = None


def acquire_single_instance_lock() -> bool:
    """Impedisce di avviare per errore più istanze locali in background su Windows."""
    global _WINDOWS_MUTEX_HANDLE
    if sys.platform != "win32":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        mutex = kernel32.CreateMutexW(
            None, False, "Local\\FF7RevelationCollectorMonitor_v2"
        )
        last_err = kernel32.GetLastError()
        # ERROR_ALREADY_EXISTS = 183
        if last_err == 183:
            return False
        _WINDOWS_MUTEX_HANDLE = mutex
        return True
    except Exception:
        return True


def setup_logging() -> logging.Logger:
    logger = logging.getLogger("CollectorMonitor")
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    try:
        file_handler = RotatingFileHandler(
            LOG_FILE_PATH, maxBytes=2_000_000, backupCount=2, encoding="utf-8"
        )
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        )
        logger.addHandler(file_handler)
    except Exception:
        if getattr(sys, "stdout", None) is not None:
            stream_handler = logging.StreamHandler(sys.stdout)
            logger.addHandler(stream_handler)
    return logger


def load_config(config_path: Path = DEFAULT_CONFIG_PATH) -> Dict[str, Any]:
    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as f:
            cfg = json.load(f)
    else:
        cfg = {
            "url": "https://it.store.square-enix-games.com/final-fantasy-vii-revelation",
            "game_keywords": list(DEFAULT_GAME_KEYWORDS),
            "target_keywords": list(DEFAULT_TARGET_KEYWORDS),
            "platform_keywords": list(DEFAULT_PLATFORM_KEYWORDS),
            "check_interval_seconds": 25,
            "jitter_seconds": 5,
            "retailer_check_every_n_cycles": 4,
            "alert_cooldown_seconds": 300,
            "max_price_eur": DEFAULT_MAX_PRICE_EUR,
            "early_warning_enabled": True,
            "health_alert_threshold": 3,
            "stores": [dict(s) for s in DEFAULT_STORES],
            "desktop_alert": {
                "enabled": True,
                "open_browser_automatically": True,
                "sound_alarm": True,
                "alarm_duration_seconds": 6,
                "popup_window": True,
                "windows_toast": True,
            },
            "telegram": {
                "enabled": False,
                "bot_token": "INSERISCI_QUI_IL_TUO_BOT_TOKEN",
                "chat_id": "INSERISCI_QUI_IL_TUO_CHAT_ID",
                "interactive_commands": True,
                "startup_notification": True,
                "alert_burst_count": 3,
                "alert_burst_delay_seconds": 3,
            },
        }

    env_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    env_chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if env_token:
        cfg.setdefault("telegram", {})["bot_token"] = env_token
        cfg["telegram"]["enabled"] = True
    if env_chat_id:
        cfg.setdefault("telegram", {})["chat_id"] = env_chat_id
        cfg["telegram"]["enabled"] = True

    return cfg


def save_config(cfg: Dict[str, Any], config_path: Path = DEFAULT_CONFIG_PATH) -> None:
    try:
        config_path.write_text(
            json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    except Exception:
        pass


def get_configured_stores(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    stores = cfg.get("stores", [])
    if stores and isinstance(stores, list):
        return [s for s in stores if s.get("enabled", True)]
    return [dict(s) for s in DEFAULT_STORES]


def parse_price_to_eur(price_str: Optional[str]) -> Optional[float]:
    """
    Estrae il valore numerico da una stringa prezzo (es. '389,99 €', '1.099,00 €', '£349.99', '349.99 GBP', 'US$ 399.99')
    e lo converte approssimativamente in EUR per applicare il filtro anti-bagarini.
    """
    if not price_str:
        return None
    s = price_str.strip()
    currency = "EUR"
    upper = s.upper()
    if "GBP" in upper or "£" in s:
        currency = "GBP"
    elif "USD" in upper or "US$" in upper or "$" in s:
        currency = "USD"

    m = re.search(r"((?:\d{1,3}(?:[.,]\d{3})+)|\d+)(?:([.,])(\d{1,2}))?", s)
    if not m:
        return None

    int_part_raw = m.group(1)
    dec_part = m.group(3)
    int_clean = re.sub(r"[.,]", "", int_part_raw)
    try:
        val = float(f"{int_clean}.{dec_part}" if dec_part else int_clean)
    except ValueError:
        return None

    rate = CURRENCY_TO_EUR_RATE.get(currency, 1.0)
    return round(val * rate, 2)


def enforce_max_price_filter(
    result: CheckResult, max_price_eur: Optional[float]
) -> CheckResult:
    """Blocca automaticamente gli annunci sopra la soglia anti-bagarini (es. > 450 EUR)."""
    if not result.available or not max_price_eur or max_price_eur <= 0:
        return result
    eur_val = parse_price_to_eur(result.price)
    if eur_val is not None and eur_val > max_price_eur:
        return CheckResult(
            available=False,
            status_label=f"IGNORATO BAGARINO ({result.price} > {int(max_price_eur)}€)",
            reason=(
                f"Trovato su {result.store_name} a {result.price} (~{eur_val:.0f} EUR), "
                f"sopra il tetto massimo impostato di {max_price_eur:.0f} EUR."
            ),
            target_url=result.target_url,
            store_name=result.store_name,
            store_id=result.store_id,
            http_status=result.http_status,
            edition_name=result.edition_name,
            price=result.price,
            stock_qty=result.stock_qty,
            sku=result.sku,
            add_to_cart_url=result.add_to_cart_url,
            early_warnings=result.early_warnings,
            follow_up_urls=result.follow_up_urls,
            checked_at=result.checked_at,
        )
    return result


def _matches_any(text: str, patterns: List[str]) -> Optional[str]:
    normalized = " ".join(text.lower().split())
    for pat in patterns:
        m = re.search(pat, normalized, flags=re.IGNORECASE)
        if m:
            return m.group(0)
    return None


def _contains_target_keyword(text: str, keywords: List[str]) -> bool:
    normalized = text.lower().replace("’", "'")
    return any(kw.lower().replace("’", "'") in normalized for kw in keywords)


def _is_element_disabled(el: Tag) -> bool:
    if el.has_attr("disabled"):
        return True
    aria_disabled = str(el.get("aria-disabled", "")).lower()
    if aria_disabled == "true":
        return True
    classes = [c.lower() for c in el.get("class", [])]
    disabled_classes = {
        "disabled",
        "is-disabled",
        "button--disabled",
        "out-of-stock",
        "btn-disabled",
        "unavailable",
    }
    if any(c in disabled_classes for c in classes):
        return True
    style = str(el.get("style", "")).lower().replace(" ", "")
    if "display:none" in style or "visibility:hidden" in style:
        return True
    return False


def _extract_bcdata(html: str) -> Optional[Dict[str, Any]]:
    match = re.search(r"var\s+BCData\s*=\s*\{", html, flags=re.IGNORECASE)
    if not match:
        return None
    start_idx = html.find("{", match.start())
    if start_idx == -1:
        return None
    decoder = json.JSONDecoder()
    try:
        obj, _ = decoder.raw_decode(html[start_idx:])
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def extract_product_id_from_html(html: str) -> Optional[int]:
    """Estrae l'entityId numerico del prodotto Square Enix / BigCommerce."""
    soup = BeautifulSoup(html, "html.parser")
    prod_input = soup.find("input", attrs={"name": "product_id"})
    if prod_input and prod_input.get("value"):
        val = str(prod_input.get("value")).strip()
        if val.isdigit():
            return int(val)

    patterns = [
        r"cws-product-notify-form--(\d+)",
        r'"productId"\s*:\s*(\d+)',
        r'"product_id"\s*:\s*"?(\d+)"?',
        r"product_id=(\d+)",
    ]
    for pat in patterns:
        m = re.search(pat, html)
        if m:
            return int(m.group(1))
    return None


def _decode_jwt_payload(jwt_token: str) -> Optional[Dict[str, Any]]:
    parts = jwt_token.split(".")
    if len(parts) != 3:
        return None
    payload_b64 = parts[1]
    padding = "=" * (-len(payload_b64) % 4)
    try:
        raw = base64.urlsafe_b64decode(payload_b64 + padding)
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def extract_bigcommerce_graphql_token(html: str) -> Tuple[Optional[str], float]:
    """
    Estrae il Bearer Token JWT per BigCommerce Storefront GraphQL dall'HTML della pagina,
    restituendo `(token, expires_at_unix)`.
    """
    default_exp = time.time() + 900.0  # 15 minuti fallback

    # 1. Cerca chiavi esplicite comuni in BigCommerce Stencil / Catalyst
    explicit_patterns = [
        r'"storefront_api"\s*:\s*\{\s*"token"\s*:\s*"(eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)"',
        r'"graphQLToken"\s*:\s*"(eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)"',
        r'"graphqlToken"\s*:\s*"(eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)"',
        r'"graphql_token"\s*:\s*"(eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)"',
        r'storefrontApiToken["\']?\s*[:=]\s*["\'](eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)["\']',
    ]
    for pat in explicit_patterns:
        m = re.search(pat, html)
        if m:
            tok = m.group(1)
            payload = _decode_jwt_payload(tok) or {}
            exp = float(payload.get("eat") or payload.get("exp") or default_exp)
            return tok, exp

    # 2. Scansiona tutti i JWT presenti nell'HTML (anche dentro stringhe escaped JSON di stencilBootstrap)
    unescaped = html.replace('\\"', '"')
    for m in re.finditer(
        r"(eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,})",
        unescaped,
    ):
        tok = m.group(1)
        payload = _decode_jwt_payload(tok)
        if not payload:
            continue
        # Riconosce i token Storefront BigCommerce (iss="BC", sub="bc/storefront", cors, sid, store_hash, channel_id)
        is_bc = (
            payload.get("iss") == "BC"
            or "storefront" in str(payload.get("sub", "")).lower()
            or "cors" in payload
            or "sid" in payload
            or "store_hash" in payload
            or "channel_id" in payload
        )
        if is_bc:
            exp = float(payload.get("eat") or payload.get("exp") or default_exp)
            return tok, exp

    return None, 0.0


def analyze_bigcommerce_graphql_variants(
    gql_json: Dict[str, Any],
    url: str,
    store_name: str,
    store_id: str,
    target_keywords: Optional[List[str]] = None,
    platform_keywords: Optional[List[str]] = None,
) -> Optional[CheckResult]:
    """
    Analizza la risposta di `POST /graphql` su Square Enix Store (IT, EU, FR, DE).
    Individua il nodo variante che corrisponde sia alla Piattaforma (`PS5`) sia all'Edizione (`Collector's Edition`)
    e controlla `purchasable` + `inventory.isInStock` + `inventory.aggregated.availableToSell`.
    """
    if target_keywords is None:
        target_keywords = DEFAULT_TARGET_KEYWORDS
    if platform_keywords is None:
        platform_keywords = DEFAULT_PLATFORM_KEYWORDS

    if not isinstance(gql_json, dict) or "data" not in gql_json:
        return None

    data = gql_json.get("data") or {}
    product_node = None
    if isinstance(data.get("allVariants"), dict):
        product_node = data["allVariants"].get("product")
    if not product_node and isinstance(data.get("site"), dict):
        site_obj = data["site"]
        product_node = site_obj.get("product")
        if not product_node and isinstance(site_obj.get("route"), dict):
            route_node = site_obj["route"].get("node")
            if isinstance(route_node, dict) and "variants" in route_node:
                product_node = route_node

    if not isinstance(product_node, dict):
        return None

    variants_edges = (
        product_node.get("variants", {}).get("edges", [])
        if isinstance(product_node.get("variants"), dict)
        else []
    )
    if not variants_edges:
        return None

    matched_variant: Optional[Dict[str, Any]] = None
    matched_labels: List[str] = []
    early_warnings: List[str] = []

    for edge in variants_edges:
        node = edge.get("node") if isinstance(edge, dict) else None
        if not isinstance(node, dict):
            continue

        opt_edges = (
            node.get("options", {}).get("edges", [])
            if isinstance(node.get("options"), dict)
            else []
        )
        labels: List[str] = []
        for opt_edge in opt_edges:
            opt_node = opt_edge.get("node") if isinstance(opt_edge, dict) else None
            if not isinstance(opt_node, dict):
                continue
            val_edges = (
                opt_node.get("values", {}).get("edges", [])
                if isinstance(opt_node.get("values"), dict)
                else []
            )
            for val_edge in val_edges:
                val_node = val_edge.get("node") if isinstance(val_edge, dict) else None
                if isinstance(val_node, dict) and val_node.get("label"):
                    labels.append(str(val_node["label"]).strip())

        joined_labels = " | ".join(labels)
        has_edition = _contains_target_keyword(joined_labels, target_keywords)
        has_platform = (
            _contains_target_keyword(joined_labels, platform_keywords)
            if len(opt_edges) > 1
            else True
        )
        if has_edition and has_platform:
            matched_variant = node
            matched_labels = labels
            continue

        # Segnali anticipatori "Pre-Restock":
        # 1) Collector's Edition per altra console (Xbox / Switch 2) tornata disponibile
        # 2) Deluxe Edition PS5 tornata disponibile (attualmente a 0 scorte su IT)
        is_other_collector = has_edition and not has_platform
        is_ps5_deluxe = has_platform and ("deluxe" in joined_labels.lower())
        if is_other_collector or is_ps5_deluxe:
            v_purch = node.get("purchasable", node.get("isPurchasable", True))
            v_inv = node.get("inventory")
            v_in_stock = False
            v_qty: Optional[int] = None
            if isinstance(v_inv, dict):
                v_in_stock = bool(v_inv.get("isInStock", False))
                v_agg = v_inv.get("aggregated")
                if isinstance(v_agg, dict) and v_agg.get("availableToSell") is not None:
                    try:
                        v_qty = int(v_agg["availableToSell"])
                        if v_qty <= 0:
                            v_in_stock = False
                    except (ValueError, TypeError):
                        pass
            if bool(v_purch) and v_in_stock:
                v_combo = " + ".join(labels) if labels else joined_labels
                v_qty_txt = f" (Scorte: {v_qty})" if v_qty is not None else ""
                early_warnings.append(f"{v_combo}{v_qty_txt}")

    if matched_variant is None:
        return CheckResult(
            available=False,
            status_label="VARIANTE PS5 COLLECTOR ASSENTE",
            reason=f"Trovate {len(variants_edges)} varianti su {store_name}, ma nessuna combinazione PS5 + Collector.",
            target_url=url,
            store_name=store_name,
            store_id=store_id,
            early_warnings=early_warnings,
        )

    purchasable = matched_variant.get(
        "purchasable", matched_variant.get("isPurchasable", True)
    )
    inv = matched_variant.get("inventory")
    qty: Optional[int] = None
    if isinstance(inv, dict):
        is_in_stock = bool(inv.get("isInStock", False))
        agg = inv.get("aggregated")
        if isinstance(agg, dict) and agg.get("availableToSell") is not None:
            try:
                qty = int(agg["availableToSell"])
                if qty <= 0:
                    is_in_stock = False
            except (ValueError, TypeError):
                pass
    else:
        is_in_stock = bool(purchasable)

    price_str: Optional[str] = None
    prices_obj = matched_variant.get("prices")
    if isinstance(prices_obj, dict) and isinstance(prices_obj.get("price"), dict):
        p_val = prices_obj["price"].get("value")
        p_cur = prices_obj["price"].get("currencyCode", "EUR")
        if p_val is not None:
            price_str = f"{p_val:.2f} {p_cur}" if isinstance(p_val, (int, float)) else f"{p_val} {p_cur}"

    sku_val = str(matched_variant.get("sku") or "").strip() or None
    parsed_origin = urllib.parse.urlparse(url)
    add_to_cart_url: Optional[str] = None
    if sku_val and parsed_origin.scheme and parsed_origin.netloc:
        add_to_cart_url = (
            f"{parsed_origin.scheme}://{parsed_origin.netloc}"
            f"/cart.php?action=add&sku={urllib.parse.quote(sku_val)}"
        )

    combo_label = " + ".join(matched_labels) if matched_labels else "PS5 + Collector's Edition"
    qty_info = f", Scorte: {qty}" if qty is not None else ""
    price_info = f", {price_str}" if price_str else ""

    if bool(purchasable) and is_in_stock:
        return CheckResult(
            available=True,
            status_label="DISPONIBILE ORA! (GraphQL Verified)",
            reason=f"[{combo_label}] Acquistabile ora! (InStock=true{qty_info}{price_info})",
            target_url=url,
            store_name=store_name,
            store_id=store_id,
            edition_name=combo_label,
            price=price_str,
            stock_qty=qty,
            sku=sku_val,
            add_to_cart_url=add_to_cart_url,
            early_warnings=early_warnings,
        )

    return CheckResult(
        available=False,
        status_label=f"ESAURITO ({combo_label})",
        reason=f"Non in stock (InStock=false{qty_info}{price_info})",
        target_url=url,
        store_name=store_name,
        store_id=store_id,
        edition_name=combo_label,
        price=price_str,
        stock_qty=qty,
        sku=sku_val,
        add_to_cart_url=add_to_cart_url,
        early_warnings=early_warnings,
    )


def _extract_json_ld_objects(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    objects: List[Dict[str, Any]] = []
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text()
        if not raw or not raw.strip():
            continue
        try:
            data = json.loads(raw.strip())
        except json.JSONDecodeError:
            continue
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    objects.append(item)
        elif isinstance(data, dict):
            if "@graph" in data and isinstance(data["@graph"], list):
                for item in data["@graph"]:
                    if isinstance(item, dict):
                        objects.append(item)
            else:
                objects.append(data)
    return objects


def extract_bigcommerce_variant_selection(
    html: str,
    target_keywords: Optional[List[str]] = None,
    platform_keywords: Optional[List[str]] = None,
) -> Optional[BigCommerceVariantSelection]:
    """
    Estrae da `<select name="attribute[...]">` o `<input type="radio" id="attribute_<valId>_<attrId>">`
    gli ID attributo di Piattaforma (PS5) ed Edizione (Collector's Edition).
    """
    if target_keywords is None:
        target_keywords = DEFAULT_TARGET_KEYWORDS
    if platform_keywords is None:
        platform_keywords = DEFAULT_PLATFORM_KEYWORDS

    soup = BeautifulSoup(html, "html.parser")
    bc_data = _extract_bcdata(html)
    csrf_token = bc_data.get("csrf_token") if isinstance(bc_data, dict) else None
    pid_int = extract_product_id_from_html(html)
    product_id = str(pid_int) if pid_int else ""

    platform_attr_name: Optional[str] = None
    platform_value_id: Optional[str] = None
    platform_label: Optional[str] = None

    edition_attr_name: Optional[str] = None
    edition_value_id: Optional[str] = None
    edition_label: Optional[str] = None
    option_disabled = False

    # 1. Cerca nei <select name="attribute[...]">
    for select_tag in soup.find_all("select", attrs={"name": re.compile(r"^attribute\[\d+\]")}):
        attr_name = str(select_tag.get("name", "")).strip()
        for opt in select_tag.find_all("option"):
            val = str(opt.get("value") or opt.get("data-product-attribute-value") or "").strip()
            if not val:
                continue
            opt_text = opt.get_text(" ", strip=True)
            if not platform_value_id and _contains_target_keyword(opt_text, platform_keywords):
                platform_attr_name = attr_name
                platform_value_id = val
                platform_label = opt_text
            if not edition_value_id and _contains_target_keyword(opt_text, target_keywords):
                edition_attr_name = attr_name
                edition_value_id = val
                edition_label = opt_text
                if opt.has_attr("disabled") or _matches_any(opt_text, OUT_OF_STOCK_PATTERNS):
                    option_disabled = True

    # 2. Cerca anche nei radio buttons <input type="radio" name="attribute[1063]" id="attribute_1627_1063">
    if not edition_value_id or not platform_value_id:
        for radio in soup.find_all("input", attrs={"name": re.compile(r"^attribute\[\d+\]")}):
            attr_name = str(radio.get("name", "")).strip()
            radio_id = str(radio.get("id") or "").strip()
            val = str(radio.get("value") or radio.get("data-product-attribute-value") or "").strip()
            if not val and radio_id:
                m_id = re.match(r"^attribute_(\d+)_\d+$", radio_id)
                if m_id:
                    val = m_id.group(1)
            if not val:
                continue
            label_tag = soup.find("label", attrs={"for": radio_id}) if radio_id else None
            label_text = label_tag.get_text(" ", strip=True) if label_tag else ""
            if not platform_value_id and _contains_target_keyword(label_text, platform_keywords):
                platform_attr_name = attr_name
                platform_value_id = val
                platform_label = label_text
            if not edition_value_id and _contains_target_keyword(label_text, target_keywords):
                edition_attr_name = attr_name
                edition_value_id = val
                edition_label = label_text
                if (
                    radio.has_attr("disabled")
                    or (label_tag is not None and _is_element_disabled(label_tag))
                    or _matches_any(label_text, OUT_OF_STOCK_PATTERNS)
                ):
                    option_disabled = True

    if edition_attr_name and edition_value_id:
        return BigCommerceVariantSelection(
            product_id=product_id,
            csrf_token=csrf_token,
            platform_attr_name=platform_attr_name,
            platform_value_id=platform_value_id,
            platform_label=platform_label,
            edition_attr_name=edition_attr_name,
            edition_value_id=edition_value_id,
            edition_label=edition_label or "Collector's Edition",
            option_is_disabled_in_html=option_disabled,
        )
    return None


def analyze_bigcommerce_variant_response(
    api_json: Dict[str, Any],
    selection: BigCommerceVariantSelection,
    url: str,
    store_name: str,
    store_id: str,
) -> CheckResult:
    """Fallback per endpoint legacy BigCommerce `/remote/v1/product-attributes/<product_id>`."""
    data = api_json.get("data", {}) if isinstance(api_json, dict) else {}
    instock = data.get("instock")
    purchasable = data.get("purchasable")
    oos_msg = (
        data.get("out_of_stock_message")
        or data.get("purchasing_message")
        or "TEMPORANEAMENTE NON DISPONIBILE"
    )

    price_str: Optional[str] = None
    price_obj = data.get("price")
    if isinstance(price_obj, dict):
        for k in ("with_tax", "without_tax"):
            sub = price_obj.get(k)
            if isinstance(sub, dict) and sub.get("formatted"):
                price_str = str(sub["formatted"])
                break

    in_stock_attrs = data.get("in_stock_attributes")
    edition_in_stock_list = True
    if isinstance(in_stock_attrs, list):
        try:
            edition_id_int = int(selection.edition_value_id)
            if edition_id_int not in in_stock_attrs and str(
                selection.edition_value_id
            ) not in [str(x) for x in in_stock_attrs]:
                edition_in_stock_list = False
        except ValueError:
            pass

    combo_desc = f"{selection.platform_label or 'PS5'} + {selection.edition_label}"

    if instock is True and purchasable is not False and edition_in_stock_list:
        return CheckResult(
            available=True,
            status_label="DISPONIBILE ORA! (PS5 + Collector)",
            reason=f"Combinazione [{combo_desc}] acquistabile (instock=true)!",
            target_url=url,
            store_name=store_name,
            store_id=store_id,
            price=price_str,
        )

    return CheckResult(
        available=False,
        status_label="ESAURITO (PS5 + Collector)",
        reason=f"[{combo_desc}] {oos_msg}" + (f" ({price_str})" if price_str else ""),
        target_url=url,
        store_name=store_name,
        store_id=store_id,
        price=price_str,
    )


def analyze_square_enix_page(
    html: str,
    url: str,
    target_keywords: Optional[List[str]] = None,
    http_status: int = 200,
    store_name: str = "Square Enix Store",
    store_id: str = "sqex_it",
    platform_keywords: Optional[List[str]] = None,
) -> CheckResult:
    """
    Analizza l'HTML di una pagina prodotto diretta.
    Se la pagina contiene un selettore multi-edizione (`attribute[...]`), non si fida MAI
    del pulsante statico `Pre-ordina` iniziale (che appartiene alla Day One Edition).
    """
    if target_keywords is None:
        target_keywords = DEFAULT_TARGET_KEYWORDS
    if platform_keywords is None:
        platform_keywords = DEFAULT_PLATFORM_KEYWORDS

    if http_status == 404:
        return CheckResult(
            available=False,
            status_label="PAGINA NON ANCORA ATTIVA (404)",
            reason="Pagina non ancora pubblicata sullo store (HTTP 404).",
            target_url=url,
            store_name=store_name,
            store_id=store_id,
            http_status=http_status,
        )

    if http_status in (403, 429, 503):
        return CheckResult(
            available=False,
            status_label=f"PROTEZIONE / RATE LIMIT ({http_status})",
            reason=f"Risposta HTTP {http_status}, nuovo tentativo al prossimo ciclo.",
            target_url=url,
            store_name=store_name,
            store_id=store_id,
            http_status=http_status,
        )

    if http_status >= 400:
        return CheckResult(
            available=False,
            status_label=f"ERRORE HTTP {http_status}",
            reason=f"Risposta HTTP {http_status}.",
            target_url=url,
            store_name=store_name,
            store_id=store_id,
            http_status=http_status,
        )

    if _matches_any(html[:8000], CAPTCHA_PATTERNS):
        return CheckResult(
            available=False,
            status_label="ANTI-BOT / CAPTCHA",
            reason=f"Sfida anti-bot rilevata su {store_name}; riprovo al prossimo giro.",
            target_url=url,
            store_name=store_name,
            store_id=store_id,
            http_status=403,
        )

    variant_sel = extract_bigcommerce_variant_selection(
        html, target_keywords=target_keywords, platform_keywords=platform_keywords
    )
    if variant_sel is not None:
        if variant_sel.option_is_disabled_in_html:
            return CheckResult(
                available=False,
                status_label="ESAURITO (Opzione Disabilitata)",
                reason=f"L'opzione '{variant_sel.edition_label}' è disabilitata / non disponibile.",
                target_url=url,
                store_name=store_name,
                store_id=store_id,
                http_status=http_status,
            )
        return CheckResult(
            available=False,
            status_label="ATTESA VERIFICA VARIANTE API",
            reason=(
                f"Pagina multi-edizione ({variant_sel.platform_label or 'PS5'} + "
                f"Collector ID={variant_sel.edition_value_id}): in attesa di risposta API GraphQL."
            ),
            target_url=url,
            store_name=store_name,
            store_id=store_id,
            http_status=424,
        )

    soup = BeautifulSoup(html, "html.parser")
    page_title = soup.title.get_text(" ", strip=True) if soup.title else ""
    h1_tag = soup.find("h1")
    h1_text = h1_tag.get_text(" ", strip=True) if h1_tag else ""
    page_is_collector_specific = _contains_target_keyword(
        f"{page_title} {h1_text} {url}", target_keywords
    )

    follow_up_urls: List[str] = []
    for a_tag in soup.find_all("a", href=True):
        href = str(a_tag["href"]).strip()
        link_text = a_tag.get_text(" ", strip=True)
        title_attr = str(a_tag.get("title", ""))
        if _contains_target_keyword(f"{link_text} {title_attr} {href}", target_keywords):
            full_link = urllib.parse.urljoin(url, href)
            if (
                full_link.startswith("http")
                and full_link.rstrip("/") != url.rstrip("/")
                and "#" not in href
                and full_link not in follow_up_urls
            ):
                follow_up_urls.append(full_link)

    collector_containers: List[Tag] = []
    candidate_selectors = [
        "[data-edition]",
        ".product-edition",
        ".edition-card",
        ".edition-item",
        ".card",
        ".productView-edition",
    ]
    seen_ids = set()
    for selector in candidate_selectors:
        for el in soup.select(selector):
            text_content = el.get_text(" ", strip=True)
            if 10 <= len(text_content) <= 800 and _contains_target_keyword(
                text_content, target_keywords
            ):
                if id(el) not in seen_ids:
                    seen_ids.add(id(el))
                    collector_containers.append(el)

    collector_containers.sort(key=lambda t: len(t.get_text(" ", strip=True)))

    for container in collector_containers:
        action_elements = container.find_all(["button", "a", "input"])
        for act in action_elements:
            act_text = act.get_text(" ", strip=True)
            if act.name == "input":
                act_text = f"{act_text} {act.get('value', '')}".strip()

            oos_match = _matches_any(act_text, OUT_OF_STOCK_PATTERNS)
            if oos_match:
                return CheckResult(
                    available=False,
                    status_label="ESAURITO / LISTA D'ATTESA",
                    reason=f"Trovato '{oos_match}' nel box Collector's Edition.",
                    target_url=url,
                    store_name=store_name,
                    store_id=store_id,
                    http_status=http_status,
                    follow_up_urls=follow_up_urls,
                )

            in_stock_match = _matches_any(act_text, IN_STOCK_BUTTON_PATTERNS)
            if in_stock_match and not _is_element_disabled(act):
                target_link = url
                if act.name == "a" and act.get("href"):
                    href_val = str(act.get("href"))
                    if not href_val.startswith("#") and not href_val.startswith(
                        "javascript:"
                    ):
                        target_link = urllib.parse.urljoin(url, href_val)
                return CheckResult(
                    available=True,
                    status_label="DISPONIBILE ORA!",
                    reason=f"Pulsante attivo '{act_text}' rilevato per la Collector's Edition!",
                    target_url=target_link,
                    store_name=store_name,
                    store_id=store_id,
                    http_status=http_status,
                    follow_up_urls=follow_up_urls,
                )

    json_ld_objects = _extract_json_ld_objects(soup)
    for obj in json_ld_objects:
        obj_type = str(obj.get("@type", "")).lower()
        if "product" not in obj_type:
            continue

        prod_name = str(obj.get("name", ""))
        offers = obj.get("offers", [])
        if isinstance(offers, dict):
            offers = [offers]
        elif not isinstance(offers, list):
            offers = []

        for offer in offers:
            if not isinstance(offer, dict):
                continue
            offer_name = f"{prod_name} {offer.get('name', '')} {offer.get('description', '')}"
            is_target_offer = (
                _contains_target_keyword(offer_name, target_keywords)
                or page_is_collector_specific
            )
            if not is_target_offer:
                continue

            avail_raw = str(offer.get("availability", "")).lower()
            avail_slug = avail_raw.rsplit("/", 1)[-1].replace("_", "")
            price_val = offer.get("price")
            currency = offer.get("priceCurrency", "EUR")
            price_str = f"{price_val} {currency}".strip() if price_val else None

            if avail_slug in SCHEMA_IN_STOCK_VALUES:
                return CheckResult(
                    available=True,
                    status_label="DISPONIBILE (Schema.org InStock/PreOrder)",
                    reason=f"Metadati prodotto indicano disponibilità '{avail_raw.rsplit('/', 1)[-1]}'.",
                    target_url=str(offer.get("url") or url),
                    store_name=store_name,
                    store_id=store_id,
                    http_status=http_status,
                    edition_name=prod_name or "Collector's Edition",
                    price=price_str,
                    follow_up_urls=follow_up_urls,
                )
            if avail_slug in SCHEMA_OUT_OF_STOCK_VALUES:
                return CheckResult(
                    available=False,
                    status_label="ESAURITO (Schema.org OutOfStock)",
                    reason=f"Metadati prodotto indicano '{avail_raw.rsplit('/', 1)[-1]}'.",
                    target_url=url,
                    store_name=store_name,
                    store_id=store_id,
                    http_status=http_status,
                    edition_name=prod_name or "Collector's Edition",
                    price=price_str,
                    follow_up_urls=follow_up_urls,
                )

    bc_data = _extract_bcdata(html)
    if bc_data and isinstance(bc_data.get("product_attributes"), dict):
        attrs = bc_data["product_attributes"]
        instock = attrs.get("instock")
        purchasable = attrs.get("purchasable")
        oos_msg = attrs.get("out_of_stock_message") or "Non disponibile"
        if instock is True and purchasable is not False:
            return CheckResult(
                available=True,
                status_label="DISPONIBILE (BigCommerce Stock OK)",
                reason="BCData.product_attributes indica instock=true e acquistabile.",
                target_url=url,
                store_name=store_name,
                store_id=store_id,
                http_status=http_status,
                follow_up_urls=follow_up_urls,
            )
        if instock is False or purchasable is False:
            return CheckResult(
                available=False,
                status_label="ESAURITO (BigCommerce Out of Stock)",
                reason=f"BCData indica non disponibile ({oos_msg}).",
                target_url=url,
                store_name=store_name,
                store_id=store_id,
                http_status=http_status,
                follow_up_urls=follow_up_urls,
            )

    if page_is_collector_specific:
        main_buttons = soup.select(
            "#form-action-addToCart, [data-button-type='add-cart'], #add-to-cart-button, "
            "#buy-now-button, .form-action .button, button.button--primary, a.button--primary"
        )
        for btn in main_buttons:
            btn_text = btn.get_text(" ", strip=True)
            if btn.name == "input":
                btn_text = f"{btn_text} {btn.get('value', '')}".strip()

            oos_match = _matches_any(btn_text, OUT_OF_STOCK_PATTERNS)
            if oos_match:
                return CheckResult(
                    available=False,
                    status_label="ESAURITO",
                    reason=f"Pulsante principale indica '{btn_text}'.",
                    target_url=url,
                    store_name=store_name,
                    store_id=store_id,
                    http_status=http_status,
                    follow_up_urls=follow_up_urls,
                )

            in_stock_match = _matches_any(btn_text, IN_STOCK_BUTTON_PATTERNS)
            if in_stock_match and not _is_element_disabled(btn):
                return CheckResult(
                    available=True,
                    status_label="DISPONIBILE ORA!",
                    reason=f"Pulsante principale attivo '{btn_text}'.",
                    target_url=url,
                    store_name=store_name,
                    store_id=store_id,
                    http_status=http_status,
                    follow_up_urls=follow_up_urls,
                )

    body_text = soup.get_text(" ", strip=True)
    oos_body = _matches_any(body_text, OUT_OF_STOCK_PATTERNS)
    if oos_body:
        return CheckResult(
            available=False,
            status_label="NON DISPONIBILE",
            reason=f"Rilevato testo '{oos_body}' nella pagina.",
            target_url=url,
            store_name=store_name,
            store_id=store_id,
            http_status=http_status,
            follow_up_urls=follow_up_urls,
        )

    return CheckResult(
        available=False,
        status_label="NON DISPONIBILE / IN ATTESA",
        reason="Nessun pulsante di acquisto attivo trovato per la Collector's Edition.",
        target_url=url,
        store_name=store_name,
        store_id=store_id,
        http_status=http_status,
        follow_up_urls=follow_up_urls,
    )


def _extract_best_product_link(card: Tag, base_url: str) -> str:
    """Estrae il link diretto alla scheda prodotto (evitando link sponsorizzati/help)."""
    # Priorità 1: link dentro h2 / h3 o con /dp/ o /product/
    for sel in ("h2 a[href]", "h3 a[href]", "a[href*='/dp/']", "a[href*='/gp/product/']"):
        found = card.select_one(sel)
        if found and found.get("href"):
            href = str(found["href"]).strip()
            if not href.startswith("#") and not href.startswith("javascript:"):
                return urllib.parse.urljoin(base_url, href)

    # Priorità 2: primo link valido non di aiuto/recensioni
    for a_tag in card.find_all("a", href=True):
        href = str(a_tag["href"]).strip()
        if (
            not href.startswith("#")
            and not href.startswith("javascript:")
            and "/help/" not in href
            and "#customerReviews" not in href
        ):
            return urllib.parse.urljoin(base_url, href)
    return base_url


def analyze_retailer_search_page(
    html: str,
    url: str,
    game_keywords: Optional[List[str]] = None,
    target_keywords: Optional[List[str]] = None,
    platform_keywords: Optional[List[str]] = None,
    http_status: int = 200,
    store_name: str = "Retailer",
    store_id: str = "retailer",
) -> CheckResult:
    """
    Analizza le pagine di ricerca dei rivenditori.
    Segnala DISPONIBILE solo se trova una card che:
    1) contiene il titolo del gioco ("Final Fantasy VII Revelation"),
    2) contiene "Collector",
    3) contiene la piattaforma PS5 (evita Xbox/Switch 2),
    4) NON è un accessorio/colonna sonora/guida,
    5) NON contiene testi di esaurito ed espone un pulsante di acquisto o prezzo valido.
    """
    if game_keywords is None:
        game_keywords = DEFAULT_GAME_KEYWORDS
    if target_keywords is None:
        target_keywords = DEFAULT_TARGET_KEYWORDS
    if platform_keywords is None:
        platform_keywords = DEFAULT_PLATFORM_KEYWORDS

    if http_status >= 400:
        return CheckResult(
            available=False,
            status_label=f"IN ATTESA / HTTP {http_status}",
            reason=f"Risposta HTTP {http_status} da {store_name}.",
            target_url=url,
            store_name=store_name,
            store_id=store_id,
            http_status=http_status,
        )

    if _matches_any(html[:12000], CAPTCHA_PATTERNS):
        return CheckResult(
            available=False,
            status_label="ANTI-BOT / CAPTCHA",
            reason=f"{store_name} ha richiesto verifica anti-bot su questa ricerca.",
            target_url=url,
            store_name=store_name,
            store_id=store_id,
            http_status=429,
        )

    soup = BeautifulSoup(html, "html.parser")

    card_selectors = [
        "[data-component-type='s-search-result']",
        ".s-result-item",
        ".product-tile",
        ".product-card",
        ".product-item",
        ".prod-item",
        "article.product",
        "li.product",
        "article",
        ".search-result-item",
    ]

    candidate_cards: List[Tag] = []
    seen = set()
    for sel in card_selectors:
        for el in soup.select(sel):
            # Ignora card sponsorizzate puramente pubblicitarie o banner enormi
            txt = el.get_text(" ", strip=True)
            if not (15 <= len(txt) <= 1500):
                continue
            if (
                _contains_target_keyword(txt, game_keywords)
                and _contains_target_keyword(txt, target_keywords)
                and _contains_target_keyword(txt, platform_keywords)
                and not _matches_any(txt, EXCLUDED_ITEM_PATTERNS)
            ):
                if id(el) not in seen:
                    seen.add(id(el))
                    candidate_cards.append(el)

    # Ordina dalla card più specifica (più piccola) alla più grande per evitare wrapper annidati
    candidate_cards.sort(key=lambda t: len(t.get_text(" ", strip=True)))

    if not candidate_cards:
        return CheckResult(
            available=False,
            status_label="NON ANCORA IN CATALOGO",
            reason=f"Nessuna Collector's Edition PS5 trovata su {store_name}.",
            target_url=url,
            store_name=store_name,
            store_id=store_id,
            http_status=http_status,
        )

    for card in candidate_cards:
        card_text = card.get_text(" ", strip=True)
        product_link = _extract_best_product_link(card, url)

        # Cattura tutti i prezzi nella card (inclusi migliaia es. 1.099,00 €, £349.99, US$ 399.99)
        price_matches = re.findall(
            r"(?:(?:US\$|€|£|\$)\s*(?:\d{1,3}(?:[.,]\d{3})+|\d{2,4})(?:[.,]\d{2})?|(?:\d{1,3}(?:[.,]\d{3})+|\d{2,4})[.,]\d{2}\s*(?:€|£|\$|EUR|GBP|USD))",
            card_text,
            flags=re.IGNORECASE,
        )
        detected_price = price_matches[-1].strip() if price_matches else None

        oos_match = _matches_any(card_text, OUT_OF_STOCK_PATTERNS)
        if oos_match:
            return CheckResult(
                available=False,
                status_label="PRESENTE MA ESAURITA",
                reason=f"Scheda Collector PS5 trovata su {store_name}, ma indica '{oos_match}'.",
                target_url=product_link,
                store_name=store_name,
                store_id=store_id,
                http_status=http_status,
                price=detected_price,
            )

        in_stock_match = _matches_any(card_text, IN_STOCK_BUTTON_PATTERNS)
        if in_stock_match or detected_price:
            detail = (
                f"Pulsante '{in_stock_match}' attivo"
                if in_stock_match
                else f"Scheda attiva con prezzo {detected_price}"
            )
            return CheckResult(
                available=True,
                status_label="DROP RILEVATO!",
                reason=f"Collector's Edition PS5 rilevata su {store_name} ({detail})!",
                target_url=product_link,
                store_name=store_name,
                store_id=store_id,
                http_status=http_status,
                price=detected_price,
            )

    return CheckResult(
        available=False,
        status_label="SCHEDA RILEVATA (NON ACQUISTABILE)",
        reason=f"Trovato riferimento su {store_name}, ma senza pulsante d'acquisto o prezzo attivo.",
        target_url=url,
        store_name=store_name,
        store_id=store_id,
        http_status=http_status,
    )


def fetch_page(url: str, timeout: int = 10) -> Tuple[int, str]:
    headers = {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;q=0.9,"
            "image/avif,image/webp,image/apng,*/*;q=0.8"
        ),
        "Accept-Language": "it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "Sec-Ch-Ua": '"Chromium";v="131", "Not_A Brand";v="24"',
        "Sec-Ch-Ua-Mobile": "?0",
        "Sec-Ch-Ua-Platform": '"Windows"',
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Upgrade-Insecure-Requests": "1",
    }

    if HAS_CURL_CFFI:
        try:
            resp = curl_requests.get(
                url,
                headers=headers,
                impersonate="chrome",
                timeout=timeout,
                allow_redirects=True,
            )
            return resp.status_code, resp.text
        except Exception:
            pass

    resp = requests.get(
        url,
        headers=headers,
        timeout=timeout,
        allow_redirects=True,
    )
    return resp.status_code, resp.text


def _query_bigcommerce_graphql(
    session: Any,
    origin: str,
    referer_url: str,
    token: str,
    product_id: Optional[int],
    ua: str,
    timeout: int = 10,
) -> Tuple[int, Optional[Dict[str, Any]]]:
    gql_url = f"{origin}/graphql"
    headers = {
        "User-Agent": ua,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
        "Origin": origin,
        "Referer": referer_url,
    }
    if product_id is not None:
        payload: Dict[str, Any] = {
            "query": BIGCOMMERCE_VARIANTS_GRAPHQL_QUERY,
            "variables": {"productId": int(product_id)},
        }
    else:
        parsed = urllib.parse.urlparse(referer_url)
        payload = {
            "query": BIGCOMMERCE_ROUTE_GRAPHQL_QUERY,
            "variables": {"path": parsed.path or "/"},
        }

    resp = session.post(gql_url, json=payload, headers=headers, timeout=timeout)
    if resp.status_code == 200:
        return 200, resp.json()
    return resp.status_code, None


def fetch_square_enix_with_variant(
    url: str,
    target_keywords: List[str],
    platform_keywords: List[str],
    store_name: str,
    store_id: str,
    timeout: int = 12,
) -> CheckResult:
    """
    Controlla la disponibilità reale su Square Enix Store (IT, EU, FR, DE) per PS5 + Collector's Edition:
    1) Usa la cache del token GraphQL per interrogare `POST /graphql` in ~150ms se già acquisito.
    2) Altrimenti scarica l'HTML, estrae `product_id` + Bearer Token JWT BigCommerce e interroga `POST /graphql`.
    3) Fallback secondario: prova `/remote/v1/product-attributes/<product_id>` con `x-xsrf-token`.
    4) Fallback finale: analisi HTML statica (che blocca qualsiasi falso positivo da menu multi-edizione).
    """
    logger = logging.getLogger("CollectorMonitor")
    ua = random.choice(USER_AGENTS)
    parsed_url = urllib.parse.urlparse(url)
    origin = f"{parsed_url.scheme}://{parsed_url.netloc}"

    session: Any = (
        curl_requests.Session(impersonate="chrome")
        if HAS_CURL_CFFI
        else requests.Session()
    )

    # Fast-path: usa token GraphQL in cache (velocissimo e leggerissimo sullo store)
    cached = GLOBAL_STATE.get_graphql_cache(origin, url)
    if cached is not None:
        try:
            gql_status, gql_json = _query_bigcommerce_graphql(
                session=session,
                origin=origin,
                referer_url=url,
                token=cached.token,
                product_id=cached.product_id,
                ua=ua,
                timeout=timeout,
            )
            if gql_status == 200 and gql_json:
                gql_res = analyze_bigcommerce_graphql_variants(
                    gql_json=gql_json,
                    url=url,
                    store_name=store_name,
                    store_id=store_id,
                    target_keywords=target_keywords,
                    platform_keywords=platform_keywords,
                )
                if gql_res is not None:
                    return gql_res
            # Se il token è scaduto o revocato (401/403), invalida la cache e ricarica l'HTML
            GLOBAL_STATE.invalidate_graphql_cache(origin, url)
        except Exception:
            GLOBAL_STATE.invalidate_graphql_cache(origin, url)

    headers = {
        "User-Agent": ua,
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;q=0.9,"
            "image/avif,image/webp,image/apng,*/*;q=0.8"
        ),
        "Accept-Language": "it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "Sec-Ch-Ua": '"Chromium";v="131", "Not_A Brand";v="24"',
        "Sec-Ch-Ua-Mobile": "?0",
        "Sec-Ch-Ua-Platform": '"Windows"',
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
    }

    resp = session.get(url, headers=headers, timeout=timeout, allow_redirects=True)
    status_code = resp.status_code
    html = resp.text

    if status_code >= 400:
        return analyze_square_enix_page(
            html=html,
            url=url,
            target_keywords=target_keywords,
            http_status=status_code,
            store_name=store_name,
            store_id=store_id,
            platform_keywords=platform_keywords,
        )

    # Metodo Primario: BigCommerce Storefront GraphQL (`POST /graphql`)
    product_id = extract_product_id_from_html(html)
    gql_token, token_exp = extract_bigcommerce_graphql_token(html)
    if gql_token:
        try:
            gql_status, gql_json = _query_bigcommerce_graphql(
                session=session,
                origin=origin,
                referer_url=url,
                token=gql_token,
                product_id=product_id,
                ua=ua,
                timeout=timeout,
            )
            if gql_status == 200 and gql_json:
                gql_res = analyze_bigcommerce_graphql_variants(
                    gql_json=gql_json,
                    url=url,
                    store_name=store_name,
                    store_id=store_id,
                    target_keywords=target_keywords,
                    platform_keywords=platform_keywords,
                )
                if gql_res is not None:
                    GLOBAL_STATE.set_graphql_cache(
                        origin, url, gql_token, product_id, token_exp
                    )
                    return gql_res
            else:
                logger.warning(
                    "GraphQL status %s su %s (product_id=%s)",
                    gql_status,
                    store_name,
                    product_id,
                )
        except Exception as exc:
            logger.warning("Eccezione GraphQL su %s: %s", store_name, exc)

    # Fallback Secondario: BigCommerce Stencil `/remote/v1/product-attributes/<product_id>`
    variant_sel = extract_bigcommerce_variant_selection(
        html, target_keywords=target_keywords, platform_keywords=platform_keywords
    )
    if variant_sel and variant_sel.product_id:
        ajax_url = f"{origin}/remote/v1/product-attributes/{variant_sel.product_id}"
        form_data: Dict[str, str] = {
            "action": "add",
            "product_id": variant_sel.product_id,
            variant_sel.edition_attr_name: variant_sel.edition_value_id,
            "qty[]": "1",
        }
        if variant_sel.platform_attr_name and variant_sel.platform_value_id:
            form_data[variant_sel.platform_attr_name] = variant_sel.platform_value_id

        xsrf_cookie = None
        try:
            xsrf_cookie = session.cookies.get("XSRF-TOKEN")
        except Exception:
            pass
        csrf = variant_sel.csrf_token or xsrf_cookie

        ajax_headers = {
            "User-Agent": ua,
            "Accept": "*/*",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Origin": origin,
            "Referer": url,
            "x-requested-with": "XMLHttpRequest",
            "stencil-config": "{}",
            "stencil-options": '{"render_with":"products/bulk-discount-rates"}',
        }
        if csrf:
            ajax_headers["x-xsrf-token"] = csrf

        try:
            ajax_resp = session.post(
                ajax_url,
                data=form_data,
                headers=ajax_headers,
                timeout=timeout,
            )
            if ajax_resp.status_code == 200:
                api_json = ajax_resp.json()
                return analyze_bigcommerce_variant_response(
                    api_json=api_json,
                    selection=variant_sel,
                    url=url,
                    store_name=store_name,
                    store_id=store_id,
                )
        except Exception as exc:
            logger.warning("Fallback product-attributes fallito su %s: %s", store_name, exc)

    return analyze_square_enix_page(
        html=html,
        url=url,
        target_keywords=target_keywords,
        http_status=status_code,
        store_name=store_name,
        store_id=store_id,
        platform_keywords=platform_keywords,
    )


def check_single_store(store: Dict[str, Any], cfg: Dict[str, Any]) -> CheckResult:
    url = store["url"]
    store_name = store.get("name", url)
    store_id = store.get("id", url)
    store_type = store.get("type", "square_enix")

    game_keywords = cfg.get("game_keywords", DEFAULT_GAME_KEYWORDS)
    target_keywords = cfg.get("target_keywords", DEFAULT_TARGET_KEYWORDS)
    platform_keywords = cfg.get("platform_keywords", DEFAULT_PLATFORM_KEYWORDS)

    max_price_raw = cfg.get("max_price_eur", DEFAULT_MAX_PRICE_EUR)
    max_price_eur = float(max_price_raw) if max_price_raw is not None else None

    if store_type == "search_page":
        status_code, html = fetch_page(url, timeout=9)
        res_search = analyze_retailer_search_page(
            html=html,
            url=url,
            game_keywords=game_keywords,
            target_keywords=target_keywords,
            platform_keywords=platform_keywords,
            http_status=status_code,
            store_name=store_name,
            store_id=store_id,
        )
        return enforce_max_price_filter(res_search, max_price_eur)

    result = enforce_max_price_filter(
        fetch_square_enix_with_variant(
            url=url,
            target_keywords=target_keywords,
            platform_keywords=platform_keywords,
            store_name=store_name,
            store_id=store_id,
        ),
        max_price_eur,
    )

    if result.available:
        return result

    for sub_url in result.follow_up_urls[:2]:
        try:
            sub_result = enforce_max_price_filter(
                fetch_square_enix_with_variant(
                    url=sub_url,
                    target_keywords=target_keywords,
                    platform_keywords=platform_keywords,
                    store_name=store_name,
                    store_id=store_id,
                ),
                max_price_eur,
            )
            if sub_result.available:
                return sub_result
        except Exception:
            continue

    return result


def check_stores_parallel(
    stores: List[Dict[str, Any]], cfg: Dict[str, Any], max_workers: int = 5
) -> List[CheckResult]:
    """Controlla una lista di store in parallelo mantenendo l'ordine originale."""
    results_by_idx: Dict[int, CheckResult] = {}
    workers = max(1, min(max_workers, len(stores)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {
            pool.submit(check_single_store, store, cfg): idx
            for idx, store in enumerate(stores)
        }
        for fut in as_completed(future_map):
            idx = future_map[fut]
            store = stores[idx]
            try:
                results_by_idx[idx] = fut.result()
            except Exception as exc:
                results_by_idx[idx] = CheckResult(
                    available=False,
                    status_label="ERRORE DI RETE",
                    reason=str(exc)[:80],
                    target_url=store["url"],
                    store_name=store.get("name", store["url"]),
                    store_id=store.get("id", store["url"]),
                    http_status=599,
                )
    return [results_by_idx[i] for i in range(len(stores))]


def check_stock(cfg: Dict[str, Any]) -> CheckResult:
    stores = get_configured_stores(cfg)
    return check_single_store(stores[0], cfg)


class AlertDispatcher:
    """Gestisce gli avvisi istantanei (Telegram + Browser a latenza zero + Suono/Toast/Popup)."""

    def __init__(
        self, cfg: Dict[str, Any], logger: logging.Logger, cloud_mode: bool = False
    ) -> None:
        self.cfg = cfg
        self.logger = logger
        self.cloud_mode = cloud_mode

    def trigger_all(self, result: CheckResult, is_test: bool = False) -> None:
        desktop_cfg = self.cfg.get("desktop_alert", {})
        telegram_cfg = self.cfg.get("telegram", {})

        prefix = "[TEST] " if is_test else ""
        title = (
            f"{prefix}🔥 [{result.store_name}] FF VII REVELATION COLLECTOR DISPONIBILE!"
        )
        qty_str = f"\nScorte rilevate: {result.stock_qty}" if result.stock_qty is not None else ""
        message = (
            f"Store: {result.store_name}\n"
            f"Stato: {result.status_label}\n"
            f"Dettaglio: {result.reason}{qty_str}\n"
            f"Prezzo: {result.price or 'Vedi pagina'}\n"
            f"Link: {result.target_url}"
        )

        threads: List[threading.Thread] = []

        # 1. Apertura IMMEDIATA del browser su Windows (0ms di ritardo)
        if (
            not self.cloud_mode
            and sys.platform == "win32"
            and desktop_cfg.get("enabled", True)
            and desktop_cfg.get("open_browser_automatically", True)
        ):
            try:
                webbrowser.open(result.target_url, new=2, autoraise=True)
                self.logger.info(
                    "Browser aperto automaticamente su %s", result.target_url
                )
            except Exception as exc:
                self.logger.error("Errore apertura browser: %s", exc)

        # 2. Invio IMMEDIATO su Telegram in parallelo (NON aspetta i 7s del Toast o i 6s dell'audio!)
        if telegram_cfg.get("enabled", False):
            def _send_tg() -> None:
                if self.send_telegram_alert(result, is_test=is_test):
                    self.logger.info(
                        "Notifica Telegram inviata per %s.", result.store_name
                    )

            t_tg = threading.Thread(target=_send_tg, daemon=True)
            t_tg.start()
            threads.append(t_tg)

        # 3. Allarme sonoro, Toast e Popup Topmost su Windows in parallelo
        if (
            not self.cloud_mode
            and sys.platform == "win32"
            and desktop_cfg.get("enabled", True)
        ):
            if desktop_cfg.get("sound_alarm", True):
                duration = int(desktop_cfg.get("alarm_duration_seconds", 6))
                t_sound = threading.Thread(
                    target=self._play_alarm_sound, args=(duration,), daemon=True
                )
                t_sound.start()
                threads.append(t_sound)

            if desktop_cfg.get("windows_toast", True):
                t_toast = threading.Thread(
                    target=self._show_windows_toast,
                    args=(title, f"{result.reason} - Corri sul browser!"),
                    daemon=True,
                )
                t_toast.start()
                threads.append(t_toast)

            if desktop_cfg.get("popup_window", True):
                t_popup = threading.Thread(
                    target=self._show_topmost_popup,
                    args=(title, message),
                    daemon=True,
                )
                t_popup.start()

        for t in threads:
            t.join(timeout=25)

    @staticmethod
    def _play_alarm_sound(duration_seconds: int = 6) -> None:
        if sys.platform != "win32":
            return
        import winsound

        end_time = time.time() + max(1, duration_seconds)
        pattern = [(987, 180), (1318, 180), (1567, 220), (1975, 320)]
        while time.time() < end_time:
            for freq, dur in pattern:
                if time.time() >= end_time:
                    break
                try:
                    winsound.Beep(freq, dur)
                except RuntimeError:
                    winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            time.sleep(0.15)

    @staticmethod
    def _show_topmost_popup(title: str, message: str) -> None:
        if sys.platform != "win32":
            return
        try:
            flags = 0x00000030 | 0x00001000 | 0x00010000 | 0x00040000
            ctypes.windll.user32.MessageBoxW(0, message, title, flags)
        except Exception:
            pass

    @staticmethod
    def _show_windows_toast(title: str, body: str) -> None:
        if sys.platform != "win32":
            return
        safe_title = title.replace("'", " ").replace('"', " ")
        safe_body = body.replace("'", " ").replace('"', " ")
        ps_script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$n = New-Object System.Windows.Forms.NotifyIcon; "
            "$n.Icon = [System.Drawing.SystemIcons]::Information; "
            "$n.Visible = $true; "
            f"$n.ShowBalloonTip(7000, '{safe_title}', '{safe_body}', [System.Windows.Forms.ToolTipIcon]::Warning); "
            "Start-Sleep -Seconds 7; "
            "$n.Dispose()"
        )
        try:
            subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-WindowStyle",
                    "Hidden",
                    "-Command",
                    ps_script,
                ],
                check=False,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass

    TELEGRAM_REPLY_KEYBOARD = {
        "keyboard": [
            [{"text": "📊 Stato"}, {"text": "🔍 Controlla Ora"}],
            [{"text": "🌐 Lista Siti"}, {"text": "🩺 Salute Radar"}],
            [{"text": "🧪 Test Allarme"}],
        ],
        "resize_keyboard": True,
        "is_persistent": True,
    }

    def send_telegram_message(
        self,
        html_text: str,
        with_keyboard: bool = False,
        inline_button_url: Optional[str] = None,
        inline_button_label: str = "🛒 APRI SUBITO LA PAGINA D'ACQUISTO",
        inline_buttons: Optional[List[List[Dict[str, str]]]] = None,
    ) -> bool:
        telegram_cfg = self.cfg.get("telegram", {})
        token = str(telegram_cfg.get("bot_token", "")).strip()
        chat_id = str(telegram_cfg.get("chat_id", "")).strip()
        if (
            not token
            or not chat_id
            or "INSERISCI_QUI" in token
            or "INSERISCI_QUI" in chat_id
        ):
            return False

        api_url = f"https://api.telegram.org/bot{token}/sendMessage"
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "text": html_text,
            "parse_mode": "HTML",
            "disable_web_page_preview": False,
        }
        if inline_buttons:
            payload["reply_markup"] = {"inline_keyboard": inline_buttons}
        elif inline_button_url and inline_button_url.startswith("http"):
            payload["reply_markup"] = {
                "inline_keyboard": [
                    [{"text": inline_button_label, "url": inline_button_url}]
                ]
            }
        elif with_keyboard:
            payload["reply_markup"] = self.TELEGRAM_REPLY_KEYBOARD

        for attempt in range(2):
            try:
                resp = requests.post(api_url, json=payload, timeout=12)
                if resp.status_code == 200:
                    with GLOBAL_STATE.lock:
                        GLOBAL_STATE.telegram_last_error = None
                    return True
                err_msg = f"HTTP {resp.status_code}: {resp.text[:200]}"
                self.logger.error("Errore Telegram sendMessage (%s)", err_msg)
                safe_print(f"[TELEGRAM ERROR] {err_msg}")
                with GLOBAL_STATE.lock:
                    GLOBAL_STATE.telegram_last_error = err_msg
                # Paracadute: se Telegram rifiuta entità HTML (HTTP 400), riprova subito in testo semplice!
                if resp.status_code == 400 and "parse_mode" in payload:
                    plain_text = re.sub(r"<[^>]+>", "", html_text)
                    fallback_payload = dict(payload)
                    fallback_payload.pop("parse_mode", None)
                    fallback_payload["text"] = html_lib.unescape(plain_text)
                    fb_resp = requests.post(api_url, json=fallback_payload, timeout=12)
                    if fb_resp.status_code == 200:
                        with GLOBAL_STATE.lock:
                            GLOBAL_STATE.telegram_last_error = None
                        return True
            except Exception as exc:
                err_msg = f"Eccezione tentativo {attempt + 1}/2: {exc}"
                self.logger.error("Eccezione invio Telegram (%s)", err_msg)
                safe_print(f"[TELEGRAM ERROR] {err_msg}")
                with GLOBAL_STATE.lock:
                    GLOBAL_STATE.telegram_last_error = err_msg
            if attempt == 0:
                time.sleep(1.5)
        return False

    def register_telegram_commands_menu(self) -> None:
        telegram_cfg = self.cfg.get("telegram", {})
        token = str(telegram_cfg.get("bot_token", "")).strip()
        if not token or "INSERISCI_QUI" in token:
            return
        commands = [
            {"command": "status", "description": "Stato in tempo reale dei 14 store"},
            {"command": "check", "description": "Controlla subito tutti i siti PS5"},
            {"command": "salute", "description": "Autodiagnosi anti-cecità del radar"},
            {"command": "siti", "description": "Elenco link diretti monitorati"},
            {"command": "test", "description": "Invia una notifica di prova (con 1-Click)"},
            {"command": "help", "description": "Mostra guida e comandi"},
        ]
        try:
            requests.post(
                f"https://api.telegram.org/bot{token}/setMyCommands",
                json={"commands": commands},
                timeout=8,
            )
        except Exception:
            pass

    @staticmethod
    def build_alert_inline_buttons(result: CheckResult) -> List[List[Dict[str, str]]]:
        buttons: List[List[Dict[str, str]]] = []
        if result.add_to_cart_url and result.add_to_cart_url.startswith("http"):
            buttons.append(
                [
                    {
                        "text": "⚡ AGGIUNGI AL CARRELLO (1 CLICK)",
                        "url": result.add_to_cart_url,
                    }
                ]
            )
            buttons.append(
                [
                    {
                        "text": f"🌐 APRI PAGINA {result.store_name.upper()}",
                        "url": result.target_url,
                    }
                ]
            )
        elif result.target_url.startswith("http"):
            buttons.append(
                [
                    {
                        "text": f"🛒 APRI {result.store_name.upper()}",
                        "url": result.target_url,
                    }
                ]
            )
        return buttons

    def send_telegram_alert(self, result: CheckResult, is_test: bool = False) -> bool:
        prefix = "🧪 <b>[MESSAGGIO DI PROVA]</b>\n" if is_test else ""
        price_line = (
            f"\n💰 <b>Prezzo:</b> {html_lib.escape(result.price)}"
            if result.price
            else ""
        )
        qty_line = (
            f"\n📦 <b>Scorte rilevate:</b> {result.stock_qty}"
            if result.stock_qty is not None
            else ""
        )
        sku_line = (
            f"\n🏷 <b>SKU:</b> <code>{html_lib.escape(result.sku)}</code>"
            if result.sku
            else ""
        )
        now_str = dt.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        buttons = self.build_alert_inline_buttons(result)

        text = (
            f"{prefix}🚨 <b>COLLECTOR'S EDITION PS5 DISPONIBILE!</b> 🚨\n\n"
            f"🏪 <b>Store:</b> {html_lib.escape(result.store_name)}\n"
            f"🎮 <b>Prodotto:</b> Final Fantasy VII Revelation ({html_lib.escape(result.edition_name)})\n"
            f"✅ <b>Stato:</b> {html_lib.escape(result.status_label)}\n"
            f"ℹ️ <b>Dettaglio:</b> {html_lib.escape(result.reason)}{price_line}{qty_line}{sku_line}\n"
            f"🕒 <b>Ora:</b> {now_str}\n\n"
            f"⚡ <i>Usa il bottone 1-Click qui sotto per metterla subito nel carrello!</i>"
        )
        ok = self.send_telegram_message(text, inline_buttons=buttons)

        # Raffica 3x SOLO sui veri drop (non in modalità test) per assicurarti di sentire il telefono!
        telegram_cfg = self.cfg.get("telegram", {})
        burst_count = int(telegram_cfg.get("alert_burst_count", 3))
        burst_delay = float(telegram_cfg.get("alert_burst_delay_seconds", 3))
        if not is_test and burst_count > 1:
            for idx in range(2, min(burst_count, 5) + 1):
                time.sleep(max(1.0, burst_delay))
                short_text = (
                    f"{'🚨' * idx} <b>[RICHIAMO {idx}/{burst_count}] COLLECTOR'S EDITION PS5 DISPONIBILE!</b>\n"
                    f"🏪 <b>{html_lib.escape(result.store_name)}</b>"
                    f"{' — ' + html_lib.escape(result.price) if result.price else ''}"
                    f"{f' (Scorte: {result.stock_qty})' if result.stock_qty is not None else ''}\n"
                    f"👇 Tocca subito per completare il checkout!"
                )
                self.send_telegram_message(short_text, inline_buttons=buttons)

        return ok

    def send_early_warning_alert(
        self, result: CheckResult, variants_list: List[str]
    ) -> bool:
        joined = "\n".join(f"• <b>{html_lib.escape(v)}</b>" for v in variants_list)
        text = (
            f"⚠️ <b>SEGNALE PRE-RESTOCK RILEVATO!</b> ⚠️\n\n"
            f"🏪 <b>Store:</b> {html_lib.escape(result.store_name)}\n"
            f"👀 Varianti collegate appena tornate in stock:\n{joined}\n\n"
            f"💡 <i>Spesso Square Enix aggiorna le edizioni una dopo l'altra: "
            f"fai subito login sullo store e tieni d'occhio la <b>PS5 Collector's Edition</b> nei prossimi minuti!</i>"
        )
        return self.send_telegram_message(
            text,
            inline_button_url=result.target_url,
            inline_button_label=f"🌐 APRI {result.store_name.upper()}",
        )

    def send_health_alert(
        self, result: CheckResult, consecutive_errors: int, recovered: bool = False
    ) -> bool:
        if recovered:
            text = (
                f"💚 <b>RADAR RIPRISTINATO!</b>\n\n"
                f"🏪 <b>{html_lib.escape(result.store_name)}</b> è tornato a rispondere regolarmente (<code>HTTP {result.http_status}</code>).\n"
                f"🔍 Monitoraggio PS5 Collector's Edition nuovamente operativo al 100%!"
            )
            return self.send_telegram_message(text)

        text = (
            f"🩺 <b>ALLARME SALUTE RADAR (ANTI-CECITÀ)</b> ⚠️\n\n"
            f"🏪 <b>Store:</b> {html_lib.escape(result.store_name)}\n"
            f"❌ <b>Fallimenti consecutivi:</b> {consecutive_errors}\n"
            f"ℹ️ <b>Ultimo stato:</b> {html_lib.escape(result.status_label)} (<code>HTTP {result.http_status}</code>)\n"
            f"📝 {html_lib.escape(result.reason)}\n\n"
            f"<i>Il radar continuerà a riprovare in automatico e ti avviserà appena torna operativo.</i>"
        )
        return self.send_telegram_message(text)


class TelegramBotController(threading.Thread):
    """
    Ascolta i comandi inviati dall'utente su Telegram dallo smartphone:
    /start, /help, /status, /check, /siti, /add <Nome> <URL>, /test
    Gestisce anche HTTP 409 Conflict se un'altra istanza (es. Cloud) è già in ascolto.
    """

    def __init__(
        self,
        cfg: Dict[str, Any],
        config_path: Path,
        dispatcher: AlertDispatcher,
        logger: logging.Logger,
    ) -> None:
        super().__init__(daemon=True)
        self.cfg = cfg
        self.config_path = config_path
        self.dispatcher = dispatcher
        self.logger = logger
        self.last_update_id = 0

    def run(self) -> None:
        telegram_cfg = self.cfg.get("telegram", {})
        token = str(telegram_cfg.get("bot_token", "")).strip()
        allowed_chat_id = str(telegram_cfg.get("chat_id", "")).strip()

        if not token or "INSERISCI_QUI" in token:
            return

        self.logger.info("Controller comandi Telegram attivo in ascolto.")
        self.dispatcher.register_telegram_commands_menu()

        # Allinea l'offset iniziale così vecchi messaggi inviati a monitor spento non lanciano comandi multipli
        try:
            init_resp = requests.get(
                f"https://api.telegram.org/bot{token}/getUpdates",
                params={"timeout": 0},
                timeout=8,
            )
            if init_resp.status_code == 200:
                for upd in init_resp.json().get("result", []):
                    self.last_update_id = max(
                        self.last_update_id, int(upd["update_id"])
                    )
        except Exception:
            pass

        conflict_logged = False
        while True:
            try:
                resp = requests.get(
                    f"https://api.telegram.org/bot{token}/getUpdates",
                    params={"offset": self.last_update_id + 1, "timeout": 20},
                    timeout=25,
                )
                if resp.status_code == 200:
                    conflict_logged = False
                    data = resp.json()
                    for upd in data.get("result", []):
                        self.last_update_id = max(
                            self.last_update_id, int(upd["update_id"])
                        )
                        msg = upd.get("message") or upd.get("edited_message")
                        if not msg:
                            continue
                        chat_id = str(msg.get("chat", {}).get("id", ""))
                        if allowed_chat_id and chat_id != allowed_chat_id:
                            continue
                        text = str(msg.get("text", "")).strip()
                        if text:
                            threading.Thread(
                                target=self._handle_command,
                                args=(text,),
                                daemon=True,
                            ).start()
                elif resp.status_code == 409:
                    if not conflict_logged:
                        self.logger.warning(
                            "Telegram 409 Conflict: un'altra istanza (es. Cloud) sta già leggendo i comandi. "
                            "Gli avvisi di restock restano comunque attivi al 100%%!"
                        )
                        conflict_logged = True
                    time.sleep(30)
                else:
                    self.logger.warning(
                        "Telegram getUpdates HTTP %s: %s",
                        resp.status_code,
                        resp.text[:150],
                    )
                    time.sleep(5)
            except Exception as exc:
                self.logger.warning("Errore polling Telegram getUpdates: %s", exc)
                time.sleep(5)

    @staticmethod
    def normalize_user_input_to_command(text: str) -> str:
        """Mappa pulsanti rapidi e messaggi liberi (es. 'Ciao', 'stato', 'controlla') ai comandi."""
        stripped = text.strip()
        lower = stripped.lower()
        if stripped.startswith("/"):
            return stripped
        if "stato" in lower or lower == "status":
            return "/status"
        if "salute" in lower or lower == "health":
            return "/salute"
        if "controlla" in lower or lower in ("check", "verifica"):
            return "/check"
        if "lista siti" in lower or lower in ("siti", "store", "negozi"):
            return "/siti"
        if "test" in lower or "prova" in lower:
            return "/test"
        return "/help"

    def _handle_command(self, raw_text: str) -> None:
        text = self.normalize_user_input_to_command(raw_text)
        parts = text.split()
        cmd = parts[0].lower().split("@")[0]

        if cmd in ("/start", "/help"):
            help_msg = (
                "🤖 <b>Radar Sniper FF VII Revelation Collector's Edition (PS5)</b>\n\n"
                "Comandi disponibili dal tuo smartphone:\n"
                "• /status — Stato in tempo reale dei 14 store e uptime\n"
                "• /check — Forza un controllo parallelo immediato su tutti gli store\n"
                "• /salute — Autodiagnosi anti-cecità (errori/403 e stato Square Enix)\n"
                "• /siti — Elenco completo dei siti monitorati con link diretti\n"
                "• /add <code>Nome URL</code> — Aggiunge un nuovo link da monitorare\n"
                "• /test — Invia una notifica di prova con pulsante Carrello 1-Click"
            )
            self.dispatcher.send_telegram_message(help_msg, with_keyboard=True)

        elif cmd in ("/salute", "/health"):
            with GLOBAL_STATE.lock:
                errs = dict(GLOBAL_STATE.consecutive_errors)
                results = dict(GLOBAL_STATE.latest_results)
                cycles = GLOBAL_STATE.total_cycles
                last_time = GLOBAL_STATE.last_cycle_time or "In corso..."
            sqex_ids = [k for k in results if k.startswith("sqex_")]
            healthy_sqex = sum(1 for k in sqex_ids if errs.get(k, 0) == 0)
            lines = [
                "🩺 <b>AUTODIAGNOSI SALUTE RADAR</b>",
                f"⏱ <b>Uptime:</b> {GLOBAL_STATE.uptime_str()}",
                f"🔄 <b>Cicli completati:</b> {cycles}",
                f"🕒 <b>Ultimo check:</b> {last_time}",
                f"🏪 <b>Square Enix Store sani:</b> {healthy_sqex}/{len(sqex_ids) or 6}\n",
            ]
            any_err = False
            for sid, count in errs.items():
                if count > 0:
                    any_err = True
                    r = results.get(sid)
                    name = r.store_name if r else sid
                    st = r.status_label if r else "Errore"
                    lines.append(f"⚠️ <b>{html_lib.escape(name)}</b>: {count} errori di fila ({html_lib.escape(st)})")
            if not any_err:
                lines.append("💚 <b>Tutti gli store controllati rispondono senza blocchi Cloudflare!</b>")
            self.dispatcher.send_telegram_message("\n".join(lines), with_keyboard=True)

        elif cmd == "/status":
            with GLOBAL_STATE.lock:
                results = list(GLOBAL_STATE.latest_results.values())
                cycles = GLOBAL_STATE.total_cycles
                last_time = GLOBAL_STATE.last_cycle_time or "In corso..."

            lines = [
                "📊 <b>STATO MONITORAGGIO MULTI-STORE</b>",
                f"⏱ <b>Uptime:</b> {GLOBAL_STATE.uptime_str()}",
                f"🔄 <b>Cicli completati:</b> {cycles}",
                f"🕒 <b>Ultimo check:</b> {last_time}\n",
            ]
            for r in results:
                icon = "🟢" if r.available else ("🟡" if r.http_status >= 400 else "🔴")
                price_tag = f" ({html_lib.escape(r.price)})" if r.price else ""
                lines.append(
                    f"{icon} <b>{html_lib.escape(r.store_name)}</b>: {html_lib.escape(r.status_label)}{price_tag}"
                )
            if not results:
                lines.append("⏳ <i>Primo giro di controlli in corso...</i>")
            self.dispatcher.send_telegram_message("\n".join(lines))

        elif cmd == "/siti":
            stores = get_configured_stores(self.cfg)
            lines = [f"🌐 <b>SITI MONITORATI ({len(stores)} STORE):</b>\n"]
            for idx, s in enumerate(stores, 1):
                tier = "⚡" if s.get("priority") == "high" or s.get("type") == "square_enix" else "🔎"
                lines.append(
                    f"{idx}. {tier} <a href=\"{html_lib.escape(s['url'])}\">{html_lib.escape(s['name'])}</a>"
                )
            self.dispatcher.send_telegram_message("\n".join(lines))

        elif cmd == "/check":
            self.dispatcher.send_telegram_message(
                "🔍 <i>Controllo parallelo istantaneo in corso su tutti gli store PS5...</i>"
            )
            stores = get_configured_stores(self.cfg)
            results = check_stores_parallel(stores, self.cfg, max_workers=6)
            lines = ["✅ <b>RISULTATO CONTROLLO ISTANTANEO:</b>\n"]
            for res in results:
                GLOBAL_STATE.update_result(res)
                icon = "🟢" if res.available else ("🟡" if res.http_status >= 400 else "🔴")
                price_tag = f" [{html_lib.escape(res.price)}]" if res.price else ""
                lines.append(
                    f"{icon} <b>{html_lib.escape(res.store_name)}</b>: {html_lib.escape(res.status_label)}{price_tag}"
                )
                if res.available:
                    self.dispatcher.send_telegram_alert(res, is_test=False)
            self.dispatcher.send_telegram_message("\n".join(lines))

        elif cmd == "/add":
            if len(parts) < 3:
                self.dispatcher.send_telegram_message(
                    "⚠️ Usa il formato:\n<code>/add NomeStore https://link-prodotto...</code>"
                )
                return
            name = " ".join(parts[1:-1])
            new_url = parts[-1]
            if not new_url.startswith("http"):
                self.dispatcher.send_telegram_message(
                    "⚠️ L'URL deve iniziare con http/https."
                )
                return
            new_store = {
                "id": f"custom_{int(time.time())}",
                "name": name,
                "url": new_url,
                "type": "square_enix",
                "priority": "high",
                "enabled": True,
            }
            self.cfg.setdefault("stores", []).append(new_store)
            save_config(self.cfg, self.config_path)
            self.dispatcher.send_telegram_message(
                f"✅ Aggiunto <b>{html_lib.escape(name)}</b> al monitoraggio prioritario!\nLink: {html_lib.escape(new_url)}"
            )

        elif cmd == "/test":
            base_url = self.cfg.get(
                "url",
                "https://it.store.square-enix-games.com/final-fantasy-vii-revelation",
            )
            dummy = CheckResult(
                available=True,
                status_label="TEST DA SMARTPHONE OK",
                reason="Prova completata con bottone diretto Aggiungi al Carrello 1-Click.",
                target_url=base_url,
                store_name="Square Enix Store (Italia)",
                price="389.99 EUR",
                stock_qty=2,
                sku="SFF735FE04",
                add_to_cart_url="https://it.store.square-enix-games.com/cart.php?action=add&sku=SFF735FE04",
            )
            self.dispatcher.send_telegram_alert(dummy, is_test=True)


class CloudHealthHandler(BaseHTTPRequestHandler):
    """Server HTTP multi-thread per Cloud 24/7 (Render / Koyeb / cron-job.org) e Dashboard mobile."""

    def do_HEAD(self) -> None:  # noqa: N802
        """Supporta i ping HEAD di Render.com, UptimeRobot e cron-job.org."""
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/health"):
            with GLOBAL_STATE.lock:
                sqex_it_errs = GLOBAL_STATE.consecutive_errors.get("sqex_it", 0)
                errs_snapshot = {
                    k: v for k, v in GLOBAL_STATE.consecutive_errors.items() if v > 0
                }
                tg_conf = GLOBAL_STATE.telegram_configured
                tg_startup = GLOBAL_STATE.telegram_startup_sent
                tg_err = GLOBAL_STATE.telegram_last_error
            payload = {
                "status": "ok",
                "uptime": GLOBAL_STATE.uptime_str(),
                "cycles": GLOBAL_STATE.total_cycles,
                "last_check": GLOBAL_STATE.last_cycle_time,
                "stores_monitored": len(GLOBAL_STATE.latest_results),
                "sqex_it_healthy": sqex_it_errs == 0,
                "telegram_configured": tg_conf,
                "telegram_startup_sent": tg_startup,
                "telegram_last_error": tg_err,
                "active_errors": errs_snapshot,
            }
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        with GLOBAL_STATE.lock:
            results = list(GLOBAL_STATE.latest_results.values())
            cycles = GLOBAL_STATE.total_cycles
            last_time = GLOBAL_STATE.last_cycle_time or "In corso..."

        rows = ""
        for r in results:
            badge_color = "#16a34a" if r.available else ("#ca8a04" if r.http_status >= 400 else "#dc2626")
            price_col = html_lib.escape(r.price or "—")
            rows += (
                f"<tr>"
                f"<td><b>{html_lib.escape(r.store_name)}</b></td>"
                f"<td><span style='background:{badge_color};color:#fff;padding:3px 8px;border-radius:6px;font-size:12px;'>"
                f"{html_lib.escape(r.status_label)}</span></td>"
                f"<td>{price_col}</td>"
                f"<td>{html_lib.escape(r.checked_at)}</td>"
                f"<td><a href='{html_lib.escape(r.target_url)}' target='_blank' style='color:#38bdf8;'>Apri</a></td>"
                f"</tr>"
            )

        html_page = f"""<!DOCTYPE html>
<html lang="it">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="refresh" content="25">
  <title>FF VII Revelation Collector Monitor 24/7</title>
  <style>
    body {{ font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 20px; }}
    .card {{ max-width: 960px; margin: 0 auto; background: #1e293b; border-radius: 12px; padding: 20px; box-shadow: 0 10px 25px rgba(0,0,0,0.4); }}
    h1 {{ font-size: 20px; margin-top: 0; color: #38bdf8; }}
    .meta {{ font-size: 14px; color: #94a3b8; margin-bottom: 16px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
    th, td {{ text-align: left; padding: 10px 8px; border-bottom: 1px solid #334155; }}
    th {{ color: #94a3b8; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>⚔️ Final Fantasy VII Revelation - Collector's Edition PS5 Monitor</h1>
    <div class="meta">
      Uptime: <b>{GLOBAL_STATE.uptime_str()}</b> &bull;
      Cicli: <b>{cycles}</b> &bull;
      Ultimo check: <b>{last_time}</b>
    </div>
    <table>
      <thead><tr><th>Store</th><th>Stato</th><th>Prezzo</th><th>Ora</th><th>Link</th></tr></thead>
      <tbody>{rows or '<tr><td colspan="5">Primo controllo in corso...</td></tr>'}</tbody>
    </table>
  </div>
</body>
</html>"""
        body = html_page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


def start_cloud_web_server(port: int, logger: logging.Logger) -> None:
    server = ThreadingHTTPServer(("0.0.0.0", port), CloudHealthHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    logger.info("Server Cloud / Dashboard multi-thread attivo sulla porta %d", port)


def interactive_telegram_setup(config_path: Path = DEFAULT_CONFIG_PATH) -> int:
    cfg = load_config(config_path)
    safe_print(f"\n{Fore.CYAN}=== CONFIGURAZIONE GUIDATA BOT TELEGRAM ==={Style.RESET_ALL}")
    safe_print("1. Apri Telegram e cerca @BotFather")
    safe_print("2. Invia /newbot, scegli un nome e copia il Token HTTP API\n")

    token = input("Incolla qui il tuo Bot Token Telegram: ").strip()
    if not token or ":" not in token:
        safe_print(f"{Fore.RED}[X] Token non valido.{Style.RESET_ALL}")
        return 1

    safe_print(
        f"\n{Fore.YELLOW}Ora apri la chat con il tuo nuovo bot su Telegram e premi 'Avvia' (o scrivi /start).{Style.RESET_ALL}"
    )
    safe_print("In attesa del tuo messaggio su Telegram (fino a 60 secondi)...")

    chat_id: Optional[str] = None
    for _ in range(20):
        try:
            resp = requests.get(
                f"https://api.telegram.org/bot{token}/getUpdates", timeout=8
            )
            data = resp.json()
            if data.get("ok") and data.get("result"):
                for update in reversed(data["result"]):
                    msg = (
                        update.get("message")
                        or update.get("edited_message")
                        or update.get("channel_post")
                    )
                    if msg and "chat" in msg and "id" in msg["chat"]:
                        chat_id = str(msg["chat"]["id"])
                        user_name = msg["chat"].get("first_name") or msg["chat"].get(
                            "username", "Utente"
                        )
                        safe_print(
                            f"{Fore.GREEN}[OK] Chat rilevata! Utente: {user_name} (chat_id: {chat_id}){Style.RESET_ALL}"
                        )
                        break
            if chat_id:
                break
        except Exception as exc:
            safe_print(f"{Fore.RED}Errore connessione a Telegram: {exc}{Style.RESET_ALL}")
            break
        time.sleep(3)

    if not chat_id:
        manual = input(
            "Se conosci già il tuo chat_id incollalo qui (oppure premi Invio per uscire): "
        ).strip()
        if not manual:
            return 1
        chat_id = manual

    cfg.setdefault("telegram", {})
    cfg["telegram"]["enabled"] = True
    cfg["telegram"]["bot_token"] = token
    cfg["telegram"]["chat_id"] = chat_id
    cfg["telegram"]["interactive_commands"] = True
    save_config(cfg, config_path)

    logger = setup_logging()
    dispatcher = AlertDispatcher(cfg, logger)
    dummy_result = CheckResult(
        available=True,
        status_label="BOT CONFIGURATO CORRETTAMENTE",
        reason="Puoi ora usare /status, /check, /siti direttamente in questa chat!",
        target_url=cfg["url"],
    )
    if dispatcher.send_telegram_alert(dummy_result, is_test=True):
        safe_print(
            f"{Fore.GREEN}[OK] Messaggio di prova inviato su Telegram!{Style.RESET_ALL}"
        )
        return 0
    return 1


def run_monitor_loop(
    config_path: Path = DEFAULT_CONFIG_PATH,
    once: bool = False,
    cloud_mode: bool = False,
    notify_summary: bool = False,
) -> int:
    cfg = load_config(config_path)
    logger = setup_logging()

    is_cloud = cloud_mode or bool(os.environ.get("PORT") or os.environ.get("RENDER"))

    if not once and not is_cloud:
        if not acquire_single_instance_lock():
            msg = "Il monitor Collector's Edition è già in esecuzione su questo PC!"
            logger.warning(msg)
            safe_print(f"{Fore.YELLOW}[!] {msg}{Style.RESET_ALL}")
            if sys.platform == "win32" and getattr(sys, "stdout", None) is None:
                AlertDispatcher._show_topmost_popup("Collector Monitor Già Attivo", msg)
            return 0

    dispatcher = AlertDispatcher(cfg, logger, cloud_mode=is_cloud)
    all_stores = get_configured_stores(cfg)

    base_interval = int(cfg.get("check_interval_seconds", 25))
    jitter = int(cfg.get("jitter_seconds", 5))
    retailer_every_n = max(1, int(cfg.get("retailer_check_every_n_cycles", 4)))
    cooldown = int(cfg.get("alert_cooldown_seconds", 300))
    early_warning_enabled = bool(cfg.get("early_warning_enabled", True))
    health_alert_threshold = max(1, int(cfg.get("health_alert_threshold", 3)))

    if not once and (is_cloud or os.environ.get("PORT")):
        port = int(os.environ.get("PORT", "8080"))
        start_cloud_web_server(port, logger)

    tg_cfg = cfg.get("telegram", {})
    tg_tok = str(tg_cfg.get("bot_token", "")).strip()
    tg_cid = str(tg_cfg.get("chat_id", "")).strip()
    tg_ready = bool(
        tg_cfg.get("enabled", False)
        and tg_tok
        and tg_cid
        and "INSERISCI_QUI" not in tg_tok
        and "INSERISCI_QUI" not in tg_cid
    )
    with GLOBAL_STATE.lock:
        GLOBAL_STATE.telegram_configured = tg_ready

    if (
        not once
        and tg_ready
    ):
        if tg_cfg.get("interactive_commands", True):
            bot_controller = TelegramBotController(cfg, config_path, dispatcher, logger)
            bot_controller.start()
        if tg_cfg.get("startup_notification", True):
            mode_str = "Cloud 24/7 (Render/Server)" if is_cloud else "PC Windows"
            startup_html = (
                f"🟢 <b>Radar Sniper Avviato ({mode_str})!</b>\n\n"
                f"🎯 <b>Target:</b> Final Fantasy VII Revelation — Collector's Edition (PS5)\n"
                f"🏪 <b>Store controllati:</b> {len(all_stores)} siti (6 Square Enix EU ogni ~{base_interval}s)\n"
                f"🛡️ <b>Funzioni attive:</b> Carrello 1-Click, Raffica 3x, Pre-Restock, Autodiagnosi anti-403, Filtro max 450€\n\n"
                f"👇 Usa i <b>pulsanti rapidi qui sotto</b> quando vuoi controllare:"
            )

            def _send_startup() -> None:
                ok = dispatcher.send_telegram_message(startup_html, True)
                with GLOBAL_STATE.lock:
                    GLOBAL_STATE.telegram_startup_sent = ok

            threading.Thread(target=_send_startup, daemon=True).start()

    safe_print(
        f"{Fore.CYAN}====================================================================={Style.RESET_ALL}"
    )
    safe_print(
        f"{Fore.CYAN}  MONITOR MULTI-STORE PS5 - FF VII REVELATION COLLECTOR'S EDITION    {Style.RESET_ALL}"
    )
    safe_print(
        f"{Fore.CYAN}====================================================================={Style.RESET_ALL}"
    )
    safe_print(f"  Store configurati: {len(all_stores)} (Square Enix via GraphQL + Retailer)")
    safe_print(f"  Target esatto    : Piattaforma = PS5 + Edizione = Collector's Edition")
    safe_print(
        f"  Frequenza        : Store Ufficiali ogni ~{base_interval}s (±{jitter}s) | Retailer ogni {retailer_every_n} cicli"
    )
    safe_print(
        f"  Modalità         : {'CLOUD 24/7 (Server Web + Telegram)' if is_cloud else 'LOCALE WINDOWS + TELEGRAM'}"
    )
    safe_print("  Comandi Telegram : /status, /check, /siti, /add, /test")
    safe_print(
        f"{Fore.CYAN}====================================================================={Style.RESET_ALL}\n"
    )
    logger.info(
        "Monitor avviato (%d store, modalità=%s)",
        len(all_stores),
        "CLOUD" if is_cloud else "LOCAL",
    )

    last_alert_by_store: Dict[str, float] = {}

    try:
        while True:
            cycle_num = GLOBAL_STATE.increment_cycle()
            all_stores = get_configured_stores(cfg)

            if once or (cycle_num == 1) or (cycle_num % retailer_every_n == 0):
                stores_this_cycle = all_stores
                cycle_mode = f"COMPLETO ({len(stores_this_cycle)} store)"
            else:
                stores_this_cycle = [
                    s
                    for s in all_stores
                    if s.get("priority") == "high" or s.get("type") == "square_enix"
                ]
                if not stores_this_cycle:
                    stores_this_cycle = all_stores
                cycle_mode = f"PRIORITARIO SQUARE ENIX ({len(stores_this_cycle)} store)"

            safe_print(
                f"{Fore.CYAN}--- Ciclo #{cycle_num:04d} ({dt.datetime.now().strftime('%H:%M:%S')}) - {cycle_mode} ---{Style.RESET_ALL}"
            )

            results = check_stores_parallel(stores_this_cycle, cfg, max_workers=5)
            errors_in_cycle = 0

            for result in results:
                consecutive_errs, just_recovered = GLOBAL_STATE.update_result(result)
                s_id = result.store_id
                s_name = result.store_name
                now_str = result.checked_at
                is_sqex_priority = s_id.startswith("sqex_")

                # Autodiagnosi anti-cecità sugli Square Enix Store prioritari
                if not once and is_sqex_priority and cfg.get("telegram", {}).get("enabled", False):
                    if consecutive_errs >= health_alert_threshold:
                        if GLOBAL_STATE.mark_health_alerted(s_id):
                            logger.warning(
                                "Health-Alert inviato per %s (%d errori consecutivi)",
                                s_name,
                                consecutive_errs,
                            )
                            threading.Thread(
                                target=dispatcher.send_health_alert,
                                args=(result, consecutive_errs, False),
                                daemon=True,
                            ).start()
                    elif just_recovered:
                        logger.info("Health-Recovery inviato per %s", s_name)
                        threading.Thread(
                            target=dispatcher.send_health_alert,
                            args=(result, 0, True),
                            daemon=True,
                        ).start()

                if result.available:
                    safe_print(
                        f"  [{now_str}] {Fore.GREEN}{Style.BRIGHT}★ [{s_name}] {result.status_label} ★{Style.RESET_ALL} - {result.reason}"
                    )
                    logger.info(
                        "DISPONIBILE su %s! %s (%s)",
                        s_name,
                        result.reason,
                        result.add_to_cart_url or result.target_url,
                    )
                    last_t = last_alert_by_store.get(s_id, 0.0)
                    if time.time() - last_t >= cooldown:
                        last_alert_by_store[s_id] = time.time()
                        dispatcher.trigger_all(result, is_test=False)
                else:
                    if result.http_status >= 400:
                        errors_in_cycle += 1
                    color = Fore.YELLOW if result.http_status >= 400 else Fore.RED
                    safe_print(
                        f"  [{now_str}] [{s_name:<30}] {color}{result.status_label}{Style.RESET_ALL} - {result.reason}"
                    )

                    # Segnale anticipatore Pre-Restock (solo transizioni reali 0 -> disponibile in modalità continua)
                    if (
                        early_warning_enabled
                        and not once
                        and cfg.get("telegram", {}).get("enabled", False)
                    ):
                        new_warnings = GLOBAL_STATE.detect_new_early_warnings(
                            store_id=s_id,
                            current_warnings=result.early_warnings,
                            is_baseline=(cycle_num == 1),
                            cooldown_seconds=1800,
                        )
                        if new_warnings:
                            logger.info(
                                "SEGNALE PRE-RESTOCK su %s: %s",
                                s_name,
                                ", ".join(new_warnings),
                            )
                            threading.Thread(
                                target=dispatcher.send_early_warning_alert,
                                args=(result, new_warnings),
                                daemon=True,
                            ).start()

            logger.info(
                "Ciclo #%04d completato (%s, avvisi_errore=%d)",
                cycle_num,
                cycle_mode,
                errors_in_cycle,
            )

            if once:
                if notify_summary:
                    avail_count = sum(1 for r in results if r.available)
                    lines = [
                        "☁️ <b>Verifica Cloud GitHub Actions Completata!</b>\n",
                        f"🏪 <b>Store controllati:</b> {len(results)}",
                        f"🎯 <b>Disponibili ora:</b> {avail_count}\n",
                    ]
                    for r in results:
                        icon = "🟢" if r.available else ("🟡" if r.http_status >= 400 else "🔴")
                        price_tag = f" ({html_lib.escape(r.price)})" if r.price else ""
                        lines.append(
                            f"{icon} <b>{html_lib.escape(r.store_name)}</b>: {html_lib.escape(r.status_label)}{price_tag}"
                        )
                    lines.append(
                        "\n🔕 <i>D'ora in avanti il Cloud controllerà in automatico ogni ora e ti scriverà SOLO se trova disponibilità!</i>"
                    )
                    dispatcher.send_telegram_message("\n".join(lines), with_keyboard=False)
                return 0

            sleep_time = max(
                5.0, base_interval + random.uniform(-jitter, jitter)
            )
            time.sleep(sleep_time)
    except KeyboardInterrupt:
        safe_print(f"\n{Fore.CYAN}Monitoraggio interrotto dall'utente.{Style.RESET_ALL}")
        logger.info("Monitoraggio interrotto dall'utente.")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Monitor Multi-Store Final Fantasy VII Revelation Collector's Edition PS5"
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help="Percorso del file config.json",
    )
    parser.add_argument(
        "--test",
        action="store_true",
        help="Simula il ritorno in stock per testare suoni, popup, apertura browser e Telegram",
    )
    parser.add_argument(
        "--setup-telegram",
        action="store_true",
        help="Avvia la configurazione guidata del Bot Telegram",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Esegue un singolo giro di controllo su tutti gli store e termina",
    )
    parser.add_argument(
        "--cloud",
        action="store_true",
        help="Avvia in modalità Cloud (niente popup/suoni Windows)",
    )
    parser.add_argument(
        "--notify-summary",
        action="store_true",
        help="Con --once, invia su Telegram un riepilogo del controllo anche se esaurito (utile per test Cloud)",
    )

    args = parser.parse_args()

    if args.setup_telegram:
        return interactive_telegram_setup(args.config)

    if args.test:
        cfg = load_config(args.config)
        logger = setup_logging()
        dispatcher = AlertDispatcher(cfg, logger)
        safe_print(
            f"{Fore.GREEN}Avvio simulazione di disponibilità (Test Notifiche)...{Style.RESET_ALL}"
        )
        fake_result = CheckResult(
            available=True,
            status_label="DISPONIBILE ORA! (SIMULAZIONE)",
            reason="Test completo del sistema di allarme Multi-Store (Carrello 1-Click + Browser + Suono + Popup + Telegram).",
            target_url=cfg["url"],
            store_name="Square Enix Store (Italia)",
            price="389.99 EUR",
            stock_qty=3,
            sku="SFF735FE04",
            add_to_cart_url="https://it.store.square-enix-games.com/cart.php?action=add&sku=SFF735FE04",
        )
        dispatcher.trigger_all(fake_result, is_test=True)
        safe_print(f"{Fore.GREEN}Test completato!{Style.RESET_ALL}")
        return 0

    return run_monitor_loop(
        args.config,
        once=args.once,
        cloud_mode=args.cloud,
        notify_summary=args.notify_summary,
    )


if __name__ == "__main__":
    raise SystemExit(main())
