import sys
sys.path.insert(0, '.')
from main import app

print("Admin API Routes in Swagger:")
print("=" * 50)
for route in app.routes:
    if hasattr(route, 'path') and '/admin' in route.path:
        methods = ','.join(route.methods - {'HEAD', 'OPTIONS'}) if hasattr(route, 'methods') else 'GET'
        print(f"  {methods:6} {route.path}")
print("=" * 50)
print("Total admin endpoints:", sum(1 for r in app.routes if hasattr(r, 'path') and '/admin' in r.path))
