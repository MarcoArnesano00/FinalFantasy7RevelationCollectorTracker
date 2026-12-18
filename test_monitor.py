# -*- coding: utf-8 -*-
"""Test suite completa per il parser Multi-Store (BigCommerce GraphQL, AJAX, HTML e Retailer PS5)."""

import base64
import json
from pathlib import Path

from monitor import (
    analyze_bigcommerce_graphql_variants,
    analyze_bigcommerce_variant_response,
    analyze_retailer_search_page,
    analyze_square_enix_page,
    extract_bigcommerce_graphql_token,
    extract_bigcommerce_variant_selection,
    extract_product_id_from_html,
    get_configured_stores,
    load_config,
)

TARGET_URL = "https://it.store.square-enix-games.com/final-fantasy-vii-revelation"


def _make_fake_bc_jwt(claims: dict) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').decode().rstrip("=")
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    sig = "fake_signature_1234567890abcdef"
    return f"{header}.{payload}.{sig}"


def test_graphql_real_square_enix_response_out_of_stock_vs_day_one():
    """
    Riproduce il payload reale di `POST /graphql` su Square Enix Store:
    anche se Day One Edition ha 65 copie in stock e Collector's Edition ha `purchasable: True`,
    `inventory.isInStock` è False (`availableToSell: 0`) -> DEVE risultare NON disponibile!
    """
    gql_payload = {
        "data": {
            "allVariants": {
                "product": {
                    "variants": {
                        "edges": [
                            {
                                "node": {
                                    "purchasable": True,
                                    "inventory": {
                                        "isInStock": True,
                                        "aggregated": {"availableToSell": 65, "warningLevel": 0},
                                    },
                                    "prices": {"price": {"currencyCode": "EUR", "value": 79.99}},
                                    "options": {
                                        "edges": [
                                            {
                                                "node": {
                                                    "entityId": 1062,
                                                    "displayName": "Platform",
                                                    "values": {"edges": [{"node": {"entityId": 1622, "label": "PS5"}}]},
                                                }
                                            },
                                            {
                                                "node": {
                                                    "entityId": 1063,
                                                    "displayName": "Edition",
                                                    "values": {
                                                        "edges": [{"node": {"entityId": 1626, "label": "Day One Edition"}}]
                                                    },
                                                }
                                            },
                                        ]
                                    },
                                }
                            },
                            {
                                "node": {
                                    "purchasable": True,
                                    "inventory": {
                                        "isInStock": False,
                                        "aggregated": {"availableToSell": 0, "warningLevel": 0},
                                    },
                                    "prices": {"price": {"currencyCode": "EUR", "value": 389.99}},
                                    "options": {
                                        "edges": [
                                            {
                                                "node": {
                                                    "entityId": 1062,
                                                    "displayName": "Platform",
                                                    "values": {"edges": [{"node": {"entityId": 1622, "label": "PS5"}}]},
                                                }
                                            },
                                            {
                                                "node": {
                                                    "entityId": 1063,
                                                    "displayName": "Edition",
                                                    "values": {
                                                        "edges": [
                                                            {"node": {"entityId": 1627, "label": "Collector's Edition"}}
                                                        ]
                                                    },
                                                }
                                            },
                                        ]
                                    },
                                }
                            },
                        ]
                    }
                }
            }
        }
    }
    res = analyze_bigcommerce_graphql_variants(
        gql_payload, TARGET_URL, "Square Enix Store (Italia)", "sqex_it"
    )
    assert res is not None
    assert res.available is False
    assert res.stock_qty == 0
    assert res.price == "389.99 EUR"


def test_graphql_real_square_enix_response_restock_detected_even_with_swapped_eu_attributes():
    """Verifica il caso EU/FR/DE dove Edition e Platform hanno entityId invertiti e tornano 3 copie."""
    gql_payload = {
        "data": {
            "allVariants": {
                "product": {
                    "variants": {
                        "edges": [
                            {
                                "node": {
                                    "purchasable": True,
                                    "inventory": {
                                        "isInStock": True,
                                        "aggregated": {"availableToSell": 3, "warningLevel": 0},
                                    },
                                    "prices": {"price": {"currencyCode": "EUR", "value": 389.99}},
                                    "options": {
                                        "edges": [
                                            {
                                                "node": {
                                                    "entityId": 1062,
                                                    "displayName": "Edition",
                                                    "values": {
                                                        "edges": [
                                                            {"node": {"entityId": 1621, "label": "Collector's Edition"}}
                                                        ]
                                                    },
                                                }
                                            },
                                            {
                                                "node": {
                                                    "entityId": 1063,
                                                    "displayName": "Platform",
                                                    "values": {"edges": [{"node": {"entityId": 1624, "label": "PS5"}}]},
                                                }
                                            },
                                        ]
                                    },
                                }
                            }
                        ]
                    }
                }
            }
        }
    }
    res = analyze_bigcommerce_graphql_variants(
        gql_payload,
        "https://eu.store.square-enix-games.com/final-fantasy-vii-revelation",
        "Square Enix Store (EU)",
        "sqex_eu",
    )
    assert res is not None
    assert res.available is True
    assert res.stock_qty == 3
    assert res.price == "389.99 EUR"


def test_extract_jwt_and_product_id_from_stencil_bootstrap():
    jwt_tok = _make_fake_bc_jwt({"iss": "BC", "sid": 1001864725, "eat": 1999999999})
    html = f"""
    <html>
      <body>
        <div id="cws-product-notify-form--3561"></div>
        <script>
          stencilBootstrap("product", "{{\\"graphQLToken\\":\\"{jwt_tok}\\",\\"productId\\":3561}}").load();
        </script>
      </body>
    </html>
    """
    tok, exp = extract_bigcommerce_graphql_token(html)
    assert tok == jwt_tok
    assert exp == 1999999999.0
    assert extract_product_id_from_html(html) == 3561


def test_radio_inputs_without_value_attribute_extract_ids_from_id_pattern():
    """Su Square Enix Store i radio button hanno id='attribute_1627_1063'."""
    html = """
    <html>
      <body>
        <div id="cws-product-notify-form--3561"></div>
        <input type="radio" id="attribute_1622_1062" name="attribute[1062]" value="">
        <label for="attribute_1622_1062">PS5</label>
        <input type="radio" id="attribute_1627_1063" name="attribute[1063]" value="">
        <label for="attribute_1627_1063" class="form-option unavailable">Collector's Edition</label>
      </body>
    </html>
    """
    sel = extract_bigcommerce_variant_selection(html)
    assert sel is not None
    assert sel.product_id == "3561"
    assert sel.platform_value_id == "1622"
    assert sel.edition_value_id == "1627"
    assert sel.option_is_disabled_in_html is True


def test_unselected_console_dropdown_does_not_trigger_false_positive():
    html = """
    <html>
      <body>
        <form data-cart-item-add>
          <input type="hidden" name="product_id" value="3561">
          <select name="attribute[1062]" id="attribute_1062_">
            <option value="">Seleziona opzioni</option>
            <option value="1623">Nintendo Switch 2</option>
            <option value="1622">PS5</option>
            <option value="1624">Xbox Series X/S</option>
          </select>
          <select name="attribute[1063]" id="attribute_1063_">
            <option value="">Seleziona opzioni</option>
            <option value="1626">Day One Edition</option>
            <option value="1643">Standard</option>
            <option value="1625">Deluxe Edition</option>
            <option value="1627">Collector's Edition</option>
          </select>
          <button id="form-action-addToCart" class="btn btn-primary" type="submit">
            <span>Pre-ordina</span>
          </button>
        </form>
      </body>
    </html>
    """
    sel = extract_bigcommerce_variant_selection(html)
    assert sel is not None
    static_res = analyze_square_enix_page(html, TARGET_URL)
    assert static_res.available is False

    api_oos = {
        "data": {
            "instock": False,
            "purchasable": False,
            "out_of_stock_message": "TEMPORANEAMENTE NON DISPONIBILE",
            "price": {"with_tax": {"formatted": "389,99 €"}},
            "in_stock_attributes": [1626],
        }
    }
    res_oos = analyze_bigcommerce_variant_response(
        api_oos, sel, TARGET_URL, "Square Enix Store (Italia)", "sqex_it"
    )
    assert res_oos.available is False

    api_instock = {
        "data": {
            "instock": True,
            "purchasable": True,
            "price": {"with_tax": {"formatted": "389,99 €"}},
            "in_stock_attributes": [1626, 1627],
        }
    }
    res_ok = analyze_bigcommerce_variant_response(
        api_instock, sel, TARGET_URL, "Square Enix Store (Italia)", "sqex_it"
    )
    assert res_ok.available is True


def test_collector_edition_card_out_of_stock_waiting_list():
    html = """
    <html>
      <head><title>Final Fantasy VII Revelation | Square Enix Store</title></head>
      <body>
        <div class="edition-card">
          <h3>Standard Edition</h3>
          <button class="button button--primary">Preordina</button>
        </div>
        <div class="edition-card">
          <h3>Collector's Edition</h3>
          <button class="button button--waitlist">Lista d'attesa</button>
        </div>
      </body>
    </html>
    """
    res = analyze_square_enix_page(html, TARGET_URL)
    assert res.available is False
    assert "ESAURITO" in res.status_label


def test_collector_edition_card_in_stock_preorder():
    html = """
    <html>
      <head><title>Final Fantasy VII Revelation | Square Enix Store</title></head>
      <body>
        <div class="edition-card">
          <h3>Standard Edition</h3>
          <button class="button button--primary">Preordina</button>
        </div>
        <div class="edition-card">
          <h3>Collector's Edition</h3>
          <button class="button button--primary">Preordina</button>
        </div>
      </body>
    </html>
    """
    res = analyze_square_enix_page(html, TARGET_URL)
    assert res.available is True


def test_french_and_german_square_enix_store_buttons():
    html_fr = """
    <html>
      <body>
        <div class="edition-card">
          <h3>Collector's Edition PS5</h3>
          <button class="button button--primary">Précommander</button>
        </div>
      </body>
    </html>
    """
    res_fr = analyze_square_enix_page(
        html_fr, "https://fr.store.square-enix-games.com/final-fantasy-vii-revelation"
    )
    assert res_fr.available is True

    html_fr_oos = """
    <html>
      <body>
        <div class="edition-card">
          <h3>Collector's Edition PS5</h3>
          <button class="button button--waitlist">Momentanément indisponible</button>
        </div>
      </body>
    </html>
    """
    assert (
        analyze_square_enix_page(
            html_fr_oos,
            "https://fr.store.square-enix-games.com/final-fantasy-vii-revelation",
        ).available
        is False
    )


def test_retailer_search_page_filters_wrong_platform_and_accessories():
    """Ignora Xbox/Switch 2 e colonne sonore/guide anche se contengono 'Collector'."""
    html = """
    <html>
      <body>
        <div class="s-result-item">
          <h2>Final Fantasy VII Revelation - Collector's Edition Xbox Series X</h2>
          <span>389,99 €</span>
          <button>Preordina</button>
        </div>
        <div class="s-result-item">
          <h2>Final Fantasy VII Revelation Soundtrack Collector PS5</h2>
          <span>49,99 €</span>
          <button>Acquista ora</button>
        </div>
      </body>
    </html>
    """
    res = analyze_retailer_search_page(
        html, "https://www.amazon.it/s?k=ff7", store_name="Amazon Italia"
    )
    assert res.available is False
    assert "NON ANCORA IN CATALOGO" in res.status_label


def test_retailer_search_page_collector_ps5_drop_detected_and_picks_dp_link():
    html = """
    <html>
      <body>
        <div class="s-result-item">
          <a href="/gp/help/customer/display.html">Sponsorizzato</a>
          <h2>
            <a href="/Final-Fantasy-VII-Revelation-CE/dp/B0FF7REVCE">
              Final Fantasy VII Revelation - Collector's Edition PS5
            </a>
          </h2>
          <span class="a-price">389,99 €</span>
          <button>Preordina</button>
        </div>
      </body>
    </html>
    """
    res = analyze_retailer_search_page(
        html, "https://www.amazon.it/s?k=ff7", store_name="Amazon Italia"
    )
    assert res.available is True
    assert res.target_url == "https://www.amazon.it/Final-Fantasy-VII-Revelation-CE/dp/B0FF7REVCE"
    assert res.price == "389,99 €"


def test_retailer_search_page_detects_amazon_captcha():
    html = """
    <html>
      <body>
        <form action="/errors/validateCaptcha">
          <p>Inserisci i caratteri visualizzati nello spazio sottostante</p>
        </form>
      </body>
    </html>
    """
    res = analyze_retailer_search_page(
        html, "https://www.amazon.it/s?k=ff7", store_name="Amazon Italia"
    )
    assert res.available is False
    assert "CAPTCHA" in res.status_label


def test_missing_config_loads_all_14_default_stores(tmp_path: Path):
    cfg = load_config(tmp_path / "non_existent_config.json")
    stores = get_configured_stores(cfg)
    assert len(stores) == 14
    assert cfg["max_price_eur"] == 450.0


def test_anti_scalper_max_price_filter_blocks_799_and_1099_allows_389_eur_and_349_gbp():
    from monitor import CheckResult, enforce_max_price_filter, parse_price_to_eur

    assert parse_price_to_eur("389,99 €") == 389.99
    assert parse_price_to_eur("€799,90") == 799.90
    assert parse_price_to_eur("1.099,00 €") == 1099.00
    assert 410.0 <= (parse_price_to_eur("£349.99") or 0) <= 425.0

    scalper_res = CheckResult(
        available=True,
        status_label="DROP RILEVATO!",
        reason="Trovato a 799,90 €",
        target_url="https://www.mbreseller.com/item",
        store_name="MBReseller",
        price="€799,90",
    )
    filtered = enforce_max_price_filter(scalper_res, 450.0)
    assert filtered.available is False
    assert "IGNORATO BAGARINO" in filtered.status_label

    legit_res = CheckResult(
        available=True,
        status_label="DISPONIBILE ORA!",
        reason="Listino ufficiale",
        target_url=TARGET_URL,
        store_name="Square Enix Store (Italia)",
        price="389.99 EUR",
    )
    assert enforce_max_price_filter(legit_res, 450.0).available is True

    uk_res = CheckResult(
        available=True,
        status_label="DISPONIBILE ORA!",
        reason="Listino UK",
        target_url="https://gb.store.square-enix-games.com/final-fantasy-vii-revelation",
        store_name="Square Enix Store (UK)",
        price="349.99 GBP",
    )
    assert enforce_max_price_filter(uk_res, 450.0).available is True


def test_telegram_free_text_and_buttons_normalization():
    from monitor import TelegramBotController

    assert TelegramBotController.normalize_user_input_to_command("Ciao") == "/help"
    assert TelegramBotController.normalize_user_input_to_command("📊 Stato") == "/status"
    assert (
        TelegramBotController.normalize_user_input_to_command("🩺 Salute Radar")
        == "/salute"
    )
    assert (
        TelegramBotController.normalize_user_input_to_command("🔍 Controlla Ora")
        == "/check"
    )
    assert (
        TelegramBotController.normalize_user_input_to_command("🌐 Lista Siti")
        == "/siti"
    )
    assert (
        TelegramBotController.normalize_user_input_to_command("🧪 Test Allarme")
        == "/test"
    )
    assert (
        TelegramBotController.normalize_user_input_to_command("/add Foo https://bar")
        == "/add Foo https://bar"
    )


def test_graphql_extracts_1click_cart_url_and_early_warning_signals():
    """Verifica estrazione SKU -> cart.php?action=add&sku=... e segnali anticipatori Pre-Restock."""
    from monitor import AlertDispatcher

    gql_payload = {
        "data": {
            "allVariants": {
                "product": {
                    "variants": {
                        "edges": [
                            {
                                "node": {
                                    "sku": "SFF735FE04",
                                    "purchasable": True,
                                    "inventory": {
                                        "isInStock": False,
                                        "aggregated": {"availableToSell": 0},
                                    },
                                    "prices": {"price": {"currencyCode": "EUR", "value": 389.99}},
                                    "options": {
                                        "edges": [
                                            {"node": {"values": {"edges": [{"node": {"label": "PS5"}}]}}},
                                            {"node": {"values": {"edges": [{"node": {"label": "Collector's Edition"}}]}}},
                                        ]
                                    },
                                }
                            },
                            {
                                "node": {
                                    "sku": "SFF73SFE04",
                                    "purchasable": True,
                                    "inventory": {
                                        "isInStock": True,
                                        "aggregated": {"availableToSell": 2},
                                    },
                                    "prices": {"price": {"currencyCode": "EUR", "value": 389.99}},
                                    "options": {
                                        "edges": [
                                            {"node": {"values": {"edges": [{"node": {"label": "Xbox Series X/S"}}]}}},
                                            {"node": {"values": {"edges": [{"node": {"label": "Collector's Edition"}}]}}},
                                        ]
                                    },
                                }
                            },
                            {
                                "node": {
                                    "sku": "SFF73NFE03",
                                    "purchasable": True,
                                    "inventory": {
                                        "isInStock": True,
                                        "aggregated": {"availableToSell": 8},
                                    },
                                    "prices": {"price": {"currencyCode": "EUR", "value": 109.99}},
                                    "options": {
                                        "edges": [
                                            {"node": {"values": {"edges": [{"node": {"label": "Nintendo Switch 2"}}]}}},
                                            {"node": {"values": {"edges": [{"node": {"label": "Deluxe Edition"}}]}}},
                                        ]
                                    },
                                }
                            },
                        ]
                    }
                }
            }
        }
    }
    res = analyze_bigcommerce_graphql_variants(
        gql_payload, TARGET_URL, "Square Enix Store (Italia)", "sqex_it"
    )
    assert res is not None
    assert res.available is False
    assert res.sku == "SFF735FE04"
    assert (
        res.add_to_cart_url
        == "https://it.store.square-enix-games.com/cart.php?action=add&sku=SFF735FE04"
    )
    # Deve segnalare Xbox Collector's Edition ma NON Switch 2 Deluxe Edition (già in stock)
    assert len(res.early_warnings) == 1
    assert "Xbox Series X/S" in res.early_warnings[0]

    buttons = AlertDispatcher.build_alert_inline_buttons(res)
    assert len(buttons) == 2
    assert "1 CLICK" in buttons[0][0]["text"]
    assert buttons[0][0]["url"] == res.add_to_cart_url


def test_health_state_tracks_consecutive_errors_and_recovery():
    from monitor import CheckResult, MonitorState

    st = MonitorState()
    err_res = CheckResult(
        available=False,
        status_label="PROTEZIONE / RATE LIMIT (403)",
        reason="HTTP 403",
        target_url=TARGET_URL,
        store_id="sqex_it",
        http_status=403,
    )
    ok_res = CheckResult(
        available=False,
        status_label="ESAURITO",
        reason="OK",
        target_url=TARGET_URL,
        store_id="sqex_it",
        http_status=200,
    )
    assert st.update_result(err_res) == (1, False)
    assert st.update_result(err_res) == (2, False)
    assert st.update_result(err_res) == (3, False)
    assert st.mark_health_alerted("sqex_it") is True
    assert st.mark_health_alerted("sqex_it") is False
    # Quando torna 200 OK deve segnalare just_recovered=True una sola volta
    assert st.update_result(ok_res) == (0, True)
    assert st.update_result(ok_res) == (0, False)


def test_early_warning_is_strictly_edge_triggered_no_spam_on_persistent_stock():
    from monitor import MonitorState

    st = MonitorState()
    # Ciclo 1 baseline: Germania ha già 387 copie Deluxe -> 0 avvisi
    assert (
        st.detect_new_early_warnings(
            "sqex_de", ["PS5 + Deluxe Edition (Scorte: 387)"], is_baseline=True
        )
        == []
    )
    # Ciclo 2+: Germania ha ancora 386 copie Deluxe -> 0 avvisi (anche con cooldown=0!)
    assert (
        st.detect_new_early_warnings(
            "sqex_de",
            ["PS5 + Deluxe Edition (Scorte: 386)"],
            is_baseline=False,
            cooldown_seconds=0,
        )
        == []
    )
    # Ciclo 3: improvvisamente torna Xbox Collector's Edition da 0 -> 2 -> AVVISA!
    fired = st.detect_new_early_warnings(
        "sqex_de",
        [
            "PS5 + Deluxe Edition (Scorte: 386)",
            "Xbox Series X/S + Collector's Edition (Scorte: 2)",
        ],
        is_baseline=False,
        cooldown_seconds=1800,
    )
    assert fired == ["Xbox Series X/S + Collector's Edition (Scorte: 2)"]
    # Ciclo 4: resta disponibile -> NON ripete l'avviso!
    assert (
        st.detect_new_early_warnings(
            "sqex_de",
            [
                "PS5 + Deluxe Edition (Scorte: 386)",
                "Xbox Series X/S + Collector's Edition (Scorte: 1)",
            ],
            is_baseline=False,
            cooldown_seconds=0,
        )
        == []
    )



