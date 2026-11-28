# API contract (shared by the API and UI repos)

Roles: admin, auditor, technician. JSON everywhere. Auth: SimpleJWT bearer token.

## Endpoints
- GET  /health/                      no auth
- POST /api/auth/login/              {username,password} -> {access, refresh, user:{id,username,role}}
- POST /api/auth/refresh/            {refresh} -> {access}
- GET  /api/auth/me/                 -> {id,username,role}
- GET  /api/locations/               any authenticated; all 25 locations -> [{code,row,col,is_transfer_point,pallet|null}]
- GET  /api/pallets/?status=stored|unloaded    any authenticated
- GET  /api/pallets/<id>/            any authenticated
- POST /api/operations/load/         technician|admin; {pallet_number,barcode,item_name,quantity,location}
- POST /api/operations/unload/       technician|admin; {location}
- GET  /api/shuttle/                 any authenticated
- GET  /api/dashboard/               auditor|admin; {capacity,occupied,free,history:[{date,occupied,free}] x7,recent_movements,pallets_summary}
- GET  /api/movements/               auditor|admin
- GET/POST /api/users/               admin
- PATCH /api/users/<id>/             admin; role, is_active
- POST /api/users/<id>/set-password/ admin; {password}

## Errors (every error response)
{"detail": "human readable", "code": "machine_code", "field_errors": {"field": ["msg"]}}
Statuses: 400 validation, 401 unauthenticated, 403 forbidden, 404 not found, 409 conflict.
Codes include: location_occupied, duplicate_pallet, duplicate_barcode, shuttle_unavailable, location_empty, invalid_location.

## Rules
- A1 is the transfer point: never storable, never unloadable.
- Location pattern ^[A-E][1-5]$. Capacity is 24.
- Dashboard history: last 7 calendar days (Asia/Kolkata) including today; past days = occupancy at 23:59:59, today = live; free = 24 - occupied.
