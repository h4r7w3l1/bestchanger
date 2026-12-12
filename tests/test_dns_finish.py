import asyncio

import dns.resolver

from scanner.dns_asn import get_dns_records


class _Resolver:
    def __init__(self, error):
        self.error = error

    async def resolve(self, domain, record_type):
        raise self.error


def test_resolver_failure_is_not_a_finished_check():
    records, finished = asyncio.run(
        get_dns_records("ex.example", _Resolver(dns.resolver.NoNameservers()), deadline=10**12)
    )
    assert records == []
    assert finished is False


def test_nxdomain_finishes_the_name():
    records, finished = asyncio.run(
        get_dns_records("missing.example", _Resolver(dns.resolver.NXDOMAIN()), deadline=10**12)
    )
    assert records == []
    assert finished is True
