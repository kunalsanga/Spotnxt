from services.meta.meta_api import MetaAdsService, MetaAPIError
from services.meta.campaign_publisher import publish_campaign
import inspect

# 1. sub_code attribute
e = MetaAPIError(400, 100, 'test', sub_code=1487079)
assert e.sub_code == 1487079, "sub_code missing!"
print("sub_code attribute: OK")

# 2. Geo endpoint
src = inspect.getsource(MetaAdsService.search_geo_location)
assert 'endpoint = "search"' in src, "GEO FIX MISSING!"
print("Geo endpoint /search: OK")

# 3. Retry logic uses isinstance
pub = inspect.getsource(publish_campaign)
assert 'isinstance(e, MetaAPIError)' in pub, "RETRY isinstance MISSING!"
assert 'e.sub_code == _INTEREST_INVALID_SUBCODE' in pub, "RETRY sub_code check MISSING!"
print("Retry logic: OK")

print("\nAll checks passed!")
