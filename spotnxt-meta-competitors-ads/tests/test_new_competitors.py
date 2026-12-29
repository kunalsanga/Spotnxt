"""
Tests for the IIFL Finance / Tata Capital competitor extension.

Covers the 9 competitors added to the existing config-driven mechanism:
- brand_config.py: LENDING_BRANDS / KNOWN_LENDING_PAGES / BRAND_CANONICAL_NAMES
- scraper.meta_scraper.MetaAdsScraper.KNOWN_PAGE_IDS (verified Meta page IDs)
- collect_lending_brands.py (sync collection script brand list + page cache)

Every page ID asserted here was verified against the live Meta Ad Library
(Recon resolution + Strike-phase advertiser-name check).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brand_config import (
    BRAND_CANONICAL_NAMES,
    KNOWN_LENDING_PAGES,
    LENDING_BRANDS,
    LENDING_COUNTRY,
    get_brand_config,
    get_brand_db_keys,
    get_canonical_brand_name,
    validate_page_name,
)

# Verified Meta page IDs (live Ad Library check: page resolved by Recon and
# confirmed by extracting advertiser page names from its active ads).
VERIFIED_PAGE_IDS = {
    "Muthoot Finance": "266556213460081",       # ads run via "The Muthoot Group"
    "Manappuram Finance": "189930561410127",
    "Muthoot Fincorp": "100539832725517",       # ads via "Muthoot FinCorp ONE"
    "Bajaj Housing Finance": "106889874092628",
    "Rupeek": "793835664054472",
    "Bajaj Finserv": "139731946049246",
    "Piramal Finance": "288283578284787",
    "SMFG India Credit": "901296799967512",
    "Aditya Birla Finance": "1755527671326923",  # ads via ABC housing page
}

NEW_BRANDS = list(VERIFIED_PAGE_IDS.keys())

ORIGINAL_BRANDS = [
    "KreditBee", "Moneyview", "Navi", "Fibe", "Kissht",
    "CASHe", "Stashfin", "Lendingkart", "InCred", "LoanTap",
]


class TestNewBrandsInRegistry:
    def test_all_new_brands_in_lending_brands(self):
        for brand in NEW_BRANDS:
            assert brand in LENDING_BRANDS, f"Missing from LENDING_BRANDS: {brand}"

    def test_original_brands_preserved_in_order(self):
        """Existing competitors must be preserved, in their original order."""
        assert LENDING_BRANDS[:len(ORIGINAL_BRANDS)] == ORIGINAL_BRANDS

    def test_total_brand_count(self):
        assert len(LENDING_BRANDS) == len(ORIGINAL_BRANDS) + len(NEW_BRANDS)

    def test_no_duplicate_brands(self):
        assert len(LENDING_BRANDS) == len(set(b.lower() for b in LENDING_BRANDS))


class TestNewBrandPageConfigs:
    def test_every_new_brand_has_config(self):
        for brand in NEW_BRANDS:
            config = get_brand_config(brand)
            assert config, f"Missing config for: {brand}"
            assert "page_id" in config
            assert "expected_name_variants" in config

    def test_verified_page_ids(self):
        """Page IDs must match the live-verified values (regression guard)."""
        for brand, page_id in VERIFIED_PAGE_IDS.items():
            assert get_brand_config(brand)["page_id"] == page_id, brand

    def test_page_ids_unique(self):
        page_ids = [KNOWN_LENDING_PAGES[k]["page_id"] for k in KNOWN_LENDING_PAGES]
        non_empty = [p for p in page_ids if p]
        assert len(non_empty) == len(set(non_empty))

    def test_all_configs_target_india(self):
        for brand in NEW_BRANDS:
            assert get_brand_config(brand)["country"] == LENDING_COUNTRY == "IN"

    def test_expected_domains_present(self):
        expected_domains = {
            "Muthoot Finance": "muthootfinance.com",
            "Manappuram Finance": "manappuram.com",
            "Muthoot Fincorp": "muthootfincorp.com",
            "Bajaj Housing Finance": "bajajhousingfinance.in",
            "Rupeek": "rupeek.com",
            "Bajaj Finserv": "bajajfinserv.in",
            "Piramal Finance": "piramalfinance.com",
            "SMFG India Credit": "smfgindiacredit.com",
            "Aditya Birla Finance": "adityabirlacapital.com",
        }
        for brand, domain in expected_domains.items():
            assert get_brand_config(brand)["expected_domain"] == domain, brand


class TestBrandResolution:
    def test_validate_page_names_live_resolved(self):
        """Actual page names observed in the Meta Ad Library validate as CONFIRMED."""
        cases = [
            ("Muthoot Finance", "The Muthoot Group"),
            ("Manappuram Finance", "Manappuram Finance Limited"),
            ("Muthoot Fincorp", "Muthoot FinCorp ONE"),
            ("Bajaj Housing Finance", "Bajaj Housing Finance Limited"),
            ("Rupeek", "Rupeek"),
            ("Bajaj Finserv", "Bajaj Finserv"),
            ("Piramal Finance", "Piramal Finance"),
            ("SMFG India Credit", "SMFG India Credit"),
            ("Aditya Birla Finance", "ABC \u2013 Aditya Birla Housing Finance"),
        ]
        for brand, resolved in cases:
            result = validate_page_name(brand, resolved)
            assert result["status"] == "CONFIRMED", f"{brand}: {result}"

    def test_validate_rejects_wrong_page(self):
        """A wrong page (the one Recon mis-picked for L&T Finance) is rejected."""
        result = validate_page_name("Bajaj Finserv", "Low Credit Finance")
        assert result["status"] == "REJECTED"


class TestCanonicalNamesAndDbKeys:
    def test_canonical_names(self):
        for brand in NEW_BRANDS:
            assert get_canonical_brand_name(brand) == brand

    def test_sync_script_cid_keys_map_to_canonical(self):
        cid_map = {
            "muthoot": "Muthoot Finance",
            "manappuram": "Manappuram Finance",
            "muthootfincorp": "Muthoot Fincorp",
            "bajajhousing": "Bajaj Housing Finance",
            "rupeek": "Rupeek",
            "bajajfinserv": "Bajaj Finserv",
            "piramal": "Piramal Finance",
            "smfg": "SMFG India Credit",
            "adityabirla": "Aditya Birla Finance",
        }
        for cid, canonical in cid_map.items():
            assert get_canonical_brand_name(cid) == canonical, cid

    def test_db_keys_cover_display_and_cid(self):
        """get_brand_db_keys must cover both the async pipeline competitor_id
        (display name) and the sync-script competitor_id (cid)."""
        assert set(get_brand_db_keys("Muthoot Finance")) >= {"muthoot finance", "muthoot"}
        assert set(get_brand_db_keys("Manappuram Finance")) >= {"manappuram finance", "manappuram"}
        assert set(get_brand_db_keys("SMFG India Credit")) >= {"smfg india credit", "smfg"}

    def test_legacy_fullerton_alias(self):
        assert get_canonical_brand_name("Fullerton India") == "SMFG India Credit"


class TestAsyncScraperPageIdCache:
    def test_scraper_cache_has_verified_ids(self):
        from scraper.meta_scraper import MetaAdsScraper

        for brand, page_id in VERIFIED_PAGE_IDS.items():
            key = brand.lower().strip()
            assert MetaAdsScraper.KNOWN_PAGE_IDS.get(key) == page_id, key

    def test_scraper_cache_ids_match_brand_config(self):
        from scraper.meta_scraper import MetaAdsScraper

        for brand, page_id in VERIFIED_PAGE_IDS.items():
            assert MetaAdsScraper.KNOWN_PAGE_IDS[brand.lower()] == get_brand_config(brand)["page_id"]


class TestSyncCollectionScript:
    def test_sync_script_includes_new_brands(self):
        import collect_lending_brands as coll

        by_cid = {cid: display for display, cid in coll.LENDING_BRANDS}
        expected_cids = {
            "muthoot": "Muthoot Finance",
            "manappuram": "Manappuram Finance",
            "muthootfincorp": "Muthoot Fincorp",
            "bajajhousing": "Bajaj Housing Finance",
            "rupeek": "Rupeek",
            "bajajfinserv": "Bajaj Finserv",
            "piramal": "Piramal Finance",
            "smfg": "SMFG India Credit",
            "adityabirla": "Aditya Birla Finance",
        }
        for cid, display in expected_cids.items():
            assert by_cid.get(cid) == display, cid

    def test_sync_script_page_ids_match(self):
        import collect_lending_brands as coll

        cid_map = {display: cid for display, cid in coll.LENDING_BRANDS}
        for brand, page_id in VERIFIED_PAGE_IDS.items():
            cid = cid_map[brand]
            assert coll.KNOWN_PAGE_IDS.get(cid) == page_id, cid

    def test_sync_script_preserves_original_brands(self):
        import collect_lending_brands as coll

        original = {
            "kreditbee": "KreditBee", "moneyview": "Moneyview", "navi": "Navi",
            "fibe": "Fibe", "kissht": "Kissht", "cashe": "CASHe",
            "stashfin": "Stashfin", "lendingkart": "Lendingkart",
            "increed": "InCred", "loantap": "LoanTap",
        }
        by_cid = {cid: display for display, cid in coll.LENDING_BRANDS}
        for cid, display in original.items():
            assert by_cid.get(cid) == display, cid


class TestBrandConfigConsistency:
    def test_every_lending_brand_resolves_canonically(self):
        """All brands (old + new) map through the canonical-name helper."""
        for brand in LENDING_BRANDS:
            assert get_canonical_brand_name(brand)
            assert get_brand_db_keys(brand)

    def test_canonical_names_map_back_to_registry(self):
        """Every canonical name in the alias map is a tracked brand."""
        tracked = {b.lower() for b in LENDING_BRANDS}
        for canonical in set(BRAND_CANONICAL_NAMES.values()):
            assert canonical.lower() in tracked, f"Alias map points at untracked brand: {canonical}"
