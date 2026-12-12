import asyncio
import time

from scanner.waf_cms import DeadlineReached, is_cloudflare, request_timeout, waf_patterns


def first_waf(blob):
    for name, pattern in waf_patterns.items():
        if pattern.search(blob):
            return name
    return "Not used"


def test_generic_waf_word_is_not_a_vendor():
    assert first_waf("x-header: waf") == "Not used"


def test_incapsula_is_not_instant():
    assert first_waf("x-cdn: incapsula") == "Incapsula"


def test_imperva_matches_its_own_rule():
    assert first_waf("x-cdn: imperva") == "IMPERVA"


def test_cloudflare_challenge_header():
    assert asyncio.run(is_cloudflare("cf-mitigated: challenge", ""))


def test_cloudflare_ray_alone_is_not_a_challenge():
    assert not asyncio.run(is_cloudflare("cf-ray: abc-AMS", "<html>exchange</html>"))


def test_request_timeout_stops_at_deadline():
    try:
        request_timeout(time.time() - 1)
    except DeadlineReached:
        return
    raise AssertionError("deadline did not stop the probe")
