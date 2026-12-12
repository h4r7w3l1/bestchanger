from scanner.waf_cms import extract_version, score_platform


def test_strong_script_match():
    name, method = score_platform("", '<script src="/premium_script.js"></script>')
    assert name == "premiumexchanger"
    assert method == "header/content match"


def test_generator_meta():
    page = '<meta name="generator" content="Exchanger Pro 1.4">'
    name, _method = score_platform("", page)
    assert name == "exchanger-pro"


def test_two_weak_hits_are_probable():
    page = '<div id="exchanger-app"></div><div class="exchange-widget"></div>'
    name, method = score_platform("", page)
    assert name == "exchanger-cms (probable)"
    assert method == "weak html match"


def test_money_top_link_alone_is_not_a_platform():
    name, _method = score_platform("", '<a href="https://money-top.com">rates</a>')
    assert name == "Unknown"


def test_versions_from_known_bodies():
    assert extract_version("boxexchanger", 'APP_VERSION:"2.4.1"') == "2.4.1"
    assert extract_version("premiumexchanger", "/* version: 2.7 */") == "2.7"
    assert extract_version("premiumexchanger", 'const VERSION = "2.6.1"') == "2.6.1"
    assert extract_version("iexexchanger", 'version: "9.2.0"') == "9.2.0"
    assert extract_version("exchanger-cms", '{"result":["Exchanger CMS","3.1.0"]}') == "3.1.0"
    assert extract_version("boxexchanger", 'APP_VERSION:"not a version"') is None
