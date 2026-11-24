# Database schema and how to use it

## 1. Overview

- Production and Docker use **PostgreSQL**. The connection comes from the `DATABASE_URL` environment variable (see `.env.example`). When it is empty, `config/settings.py` falls back to a local SQLite file (`db.sqlite3`, git-ignored). This is meant for local development only.
- **All models live in `core/models/`**, one module per entity. Other apps (`accounts`, `items`, `rentals`, `returns`, `notifications`) have no models of their own; they import from `core`.
- Table names are set with `db_table` in snake_case (`member`, `item`, `rental`, ...).
- Migrations live only in `core/migrations/`.
- `USE_TZ = True`, `TIME_ZONE = "Asia/Seoul"`. Datetimes are stored in UTC; use `django.utils.timezone.now()`, never `datetime.now()`.
- Primary keys are `BigAutoField`, except `Invitation` (its 8-character `code` is the key).

## 2. Entity-relationship diagram

```mermaid
erDiagram
    Member ||--o{ Invitation : "issued_by"
    Member |o--o| Invitation : "used_by"
    Member ||--o{ Rental : "member"
    Member |o--o{ Rental : "approving_manager"
    Member |o--o{ Rental : "handover_manager"
    Member |o--o{ Rental : "check_in_manager"
    Member ||--o{ Photo : "uploaded_by"
    Member ||--o{ Notification : "recipient"
    Member ||--o{ Warning : "recipient"
    Member ||--o{ Warning : "issued_by"
    Member |o--o{ StatusLog : "changed_by"

    Item ||--o{ ItemPart : "parts"
    Item ||--o{ Rental : "rentals"
    Item |o--o{ Photo : "photos"
    Item |o--o{ Notification : "linked_item"

    Rental ||--o{ RentalChecklistResult : "checklist_results"
    Rental |o--o{ Photo : "photos"
    Rental |o--o{ Notification : "linked_rental"
    Rental ||--o{ Warning : "warnings"
```

`StatusLog` points to an `Item` or a `Rental` through `target_type` + `target_id` and has **no foreign key** to them (see 4.9).

## 3. Enums (`core/models/choices.py`)

Use the enum members in code, never raw strings: `RentalStatus.ON_LOAN`, not `"On Loan"`.

| Enum | Values |
|------|--------|
| `RoleType` | Member, Manager |
| `ItemStatus` | Available, Awaiting Handover, On Loan, Awaiting Check-in, Unavailable |
| `RentalStatus` | Requested, Approved, On Loan, Return Requested, Rejected, Cancelled, Approval Revoked, Pickup Expired, Returned, Lost |
| `PhotoKind` | Registration, Handover, Return Request, Check-in |
| `ChecklistStage` | Handover, Check-in |
| `CheckInResult` | OK, Damaged or missing |
| `InvitationStatus` | Unused, Used, Expired, Cancelled |
| `WarningChannel` | In-person, Phone |
| `StatusLog.TargetType` | Item, Rental (defined inside `StatusLog`) |

Each status/kind column also has a database `CHECK` constraint, so an invalid value is rejected by the database as well.

## 4. Tables

`null` means the column accepts NULL. FK delete rules: `PROTECT` blocks deleting the referenced row, `CASCADE` deletes this row too.

### 4.1 `member` (`Member`)

The project user model (`AUTH_USER_MODEL`). Login uses `user_id`, not a username or email.

| Column | Type | Notes |
|--------|------|-------|
| `id` | bigint PK | |
| `user_id` | varchar(50), unique | login name |
| `password_hash` | varchar(255) | Python attribute is `password` |
| `name` | varchar(100) | |
| `contact_number` | varchar(20), null | |
| `role` | varchar(20) | `RoleType`, default Member |
| `is_active` | bool | default True |
| `created_at` | datetime | set automatically |
| `deactivated_at` | datetime, null | |

There is no `last_login`, `is_superuser` or permission table. `member.is_staff` is a property that is true for managers; permission helpers in `core/permissions.py` rely on it.

### 4.2 `invitation` (`Invitation`)

| Column | Type | Notes |
|--------|------|-------|
| `code` | varchar(8) PK | |
| `issued_by` | FK Member, PROTECT | related_name `issued_invitations` |
| `note` | varchar(100), null | |
| `issued_at` | datetime | set automatically |
| `expires_at` | datetime | |
| `status` | varchar(20) | `InvitationStatus`, default Unused |
| `used_by` | OneToOne Member, PROTECT, null | related_name `used_invitation` |
| `used_at` | datetime, null | |

### 4.3 `item` (`Item`)

| Column | Type | Notes |
|--------|------|-------|
| `id` | bigint PK | |
| `unique_number` | varchar(20), unique | the human-visible item number |
| `name` | varchar(100) | |
| `type` | varchar(50) | free text |
| `status` | varchar(30) | `ItemStatus`, default Available |
| `storage_location` | varchar(255), null | |
| `condition_note` | text, null | |
| `unavailable_reason` | text, null | |
| `created_at` / `updated_at` | datetime | set automatically |

### 4.4 `item_part` (`ItemPart`)

The parts that make up an item (used for the handover/check-in checklist).

| Column | Type | Notes |
|--------|------|-------|
| `id` | bigint PK | |
| `item` | FK Item, CASCADE | related_name `parts` |
| `name` | varchar(100) | |
| `quantity` | int | must be > 0 |

Unique together: (`item`, `name`).

### 4.5 `rental` (`Rental`)

One row per request/loan, from the request until the item is returned. The columns follow the lifecycle.

| Column | Type | Notes |
|--------|------|-------|
| `id` | bigint PK | |
| `item` | FK Item, PROTECT | related_name `rentals` |
| `member` | FK Member, PROTECT | the borrower; related_name `rentals` |
| `status` | varchar(30) | `RentalStatus`, default Requested |
| `purpose_note` | text, null | |
| `requested_at` | datetime | set automatically |
| `approved_at` | datetime, null | |
| `approving_manager` | FK Member, PROTECT, null | related_name `approved_rentals` |
| `rejection_reason` | text, null | |
| `pickup_expires_at` | datetime, null | |
| `handed_over_at` | datetime, null | |
| `handover_manager` | FK Member, PROTECT, null | related_name `handed_over_rentals` |
| `due_at` | datetime, null | |
| `return_requested_at` | datetime, null | |
| `return_condition_note` | text, null | |
| `return_expires_at` | datetime, null | |
| `checked_in_at` | datetime, null | |
| `check_in_manager` | FK Member, PROTECT, null | related_name `checked_in_rentals` |
| `check_in_result` | varchar(30), null | `CheckInResult` |
| `check_in_note` | text, null | |
| `is_direct_return` | bool | default False |
| `version` | int | default 1, must be > 0 |

### 4.6 `rental_checklist_result` (`RentalChecklistResult`)

One row per item part checked at handover or check-in.

| Column | Type | Notes |
|--------|------|-------|
| `id` | bigint PK | |
| `rental` | FK Rental, CASCADE | related_name `checklist_results` |
| `stage` | varchar(20) | `ChecklistStage` |
| `part_name` | varchar(100) | a copy of the part name at that moment |
| `expected_quantity` | int | must be > 0 |
| `is_present` | bool | |
| `note` | text, null | |

Unique together: (`rental`, `stage`, `part_name`).

### 4.7 `photo` (`Photo`)

A photo belongs to **exactly one** of `item` or `rental`, never both and never neither.

| Column | Type | Notes |
|--------|------|-------|
| `id` | bigint PK | |
| `item` | FK Item, CASCADE, null | related_name `photos` |
| `rental` | FK Rental, CASCADE, null | related_name `photos` |
| `kind` | varchar(30) | `PhotoKind` |
| `storage_path` | varchar(500), unique | Python attribute is `image` (`ImageField`, `upload_to=photo_upload_to`) |
| `file_size_bytes` | int | 1 to 10 485 760 (10 MB) |
| `mime_type` | varchar(50) | |
| `uploaded_by` | FK Member, PROTECT | related_name `uploaded_photos` |
| `uploaded_at` | datetime | set automatically |
| `purged_at` | datetime, null | nothing sets it yet |

- `Registration` photos are meant for an item; `Handover`, `Return Request` and `Check-in` photos for a rental. The database does not enforce this pairing.
- `MEDIA_ROOT` is private: files must never be served publicly, only through a view that checks permissions (`private_file_response` in `core/photos.py`).
- `file_size_bytes` and `mime_type` are not filled in automatically; you set them when you create the row.

### 4.8 `notification` (`Notification`)

| Column | Type | Notes |
|--------|------|-------|
| `id` | bigint PK | |
| `recipient` | FK Member, CASCADE | related_name `notifications` |
| `type` | varchar(50) | free text, no enum yet |
| `message` | text | |
| `linked_rental` | FK Rental, CASCADE, null | related_name `notifications` |
| `linked_item` | FK Item, CASCADE, null | related_name `notifications` |
| `created_at` | datetime | set automatically |
| `read_at` | datetime, null | NULL means unread |

### 4.9 `status_log` (`StatusLog`)

An audit trail of status changes for items and rentals.

| Column | Type | Notes |
|--------|------|-------|
| `id` | bigint PK | |
| `target_type` | varchar(20) | `StatusLog.TargetType` (Item or Rental) |
| `target_id` | bigint | id of the `Item` or `Rental` |
| `previous_status` | varchar(50), null | |
| `new_status` | varchar(50) | |
| `changed_by` | FK Member, PROTECT, null | related_name `status_changes`; NULL when no user did it (e.g. the scheduler) |
| `changed_at` | datetime | set automatically |
| `reason` | text, null | |

`target_id` is a plain number, not a foreign key. The database does not check that the row exists and does not delete log rows with their target. Look entries up by both columns (indexed together).

### 4.10 `warning` (`Warning`)

A warning a manager gave about a rental.

| Column | Type | Notes |
|--------|------|-------|
| `id` | bigint PK | |
| `rental` | FK Rental, CASCADE | related_name `warnings` |
| `recipient` | FK Member, CASCADE | related_name `received_warnings` (denormalized from `rental.member` for direct queries) |
| `issued_by` | FK Member, PROTECT | related_name `issued_warnings` |
| `channel` | varchar(20) | `WarningChannel` (In-person or Phone) |
| `note` | text, null | optional details about the warning |
| `issued_at` | datetime | set automatically |

## 5. Rules enforced by the database

| Rule | Where |
|------|-------|
| An item can have only **one active rental** (status Approved, On Loan or Return Requested) | `uq_rental_active_item` on `rental` |
| `due_at` must be later than `handed_over_at` (when both are set). Despite its name, `ck_due_date_future` does **not** compare with the current time, and it does **not** enforce the loan length of 1 to 14 days (FR-DUE-02). Validate that range in the application code | `ck_due_date_future` on `rental` |
| `rental.version` > 0 | `ck_rental_version_positive` |
| A photo belongs to exactly one of item/rental | `ck_photo_exclusive_arc` |
| Photo size between 1 byte and 10 MB | `ck_photo_file_size` |
| Part quantities are positive | `ck_item_part_quantity`, `ck_checklist_quantity` |
| No duplicate part name within an item, or within a rental+stage | `uq_item_part_name`, `uq_rental_checklist_part` |
| Status, role, kind, channel and check-in result values are valid | `ck_*` constraints on each table |
| One invitation per member (`used_by` is one-to-one) | `invitation.used_by` |

Partial indexes on `rental` speed up the scheduler and "my active rentals": by member (active statuses), `pickup_expires_at` (Approved), `return_expires_at` (Return Requested) and `due_at` (On Loan).

## 6. How to access the data

### 6.1 Imports

```python
from core.models import Item, Rental, Notification, RentalStatus, ItemStatus
```

Warning: `core.models.Warning` shadows Python's built-in `Warning`. Import the module instead when you need it:

```python
from core import models
models.Warning.objects.filter(rental=rental)
```

### 6.2 The user model

```python
from django.contrib.auth import get_user_model
from django.conf import settings

Member = get_user_model()                      # in code
member = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)  # in a model
```

- In views, `request.user` is a `Member`. `request.user.is_staff` is true for managers.
- Create users with `Member.objects.create_user(user_id=..., name=..., password=...)`. Do not call `Member(...).save()` with a password, because it would store the password unhashed.
- Members are never deleted (most references are `PROTECT`). Deactivate them: set `is_active=False` and `deactivated_at`.

### 6.3 Reading data

Reverse relations use the `related_name` values below.

| From | Attribute | Gives |
|------|-----------|-------|
| `member` | `rentals`, `approved_rentals`, `handed_over_rentals`, `checked_in_rentals` | rentals the member borrowed / approved / handed over / checked in |
| `member` | `notifications`, `uploaded_photos`, `status_changes` | |
| `member` | `issued_invitations`, `used_invitation` | invitations the member created / the one they signed up with |
| `member` | `received_warnings`, `issued_warnings` | |
| `item` | `parts`, `rentals`, `photos`, `notifications` | |
| `rental` | `checklist_results`, `photos`, `warnings`, `notifications` | |

Examples:

```python
from django.utils import timezone

# Items a member can request
Item.objects.filter(status=ItemStatus.AVAILABLE)

# "My rentals", newest first (select_related avoids one query per row)
Rental.objects.filter(member=request.user).select_related("item").order_by("-requested_at")

# Requests waiting for a manager
Rental.objects.filter(status=RentalStatus.REQUESTED).select_related("item", "member")

# Overdue loans
Rental.objects.filter(status=RentalStatus.ON_LOAN, due_at__lt=timezone.now())

# Unread notifications of the current user
request.user.notifications.filter(read_at__isnull=True)

# Parts of an item and registration photos
item.parts.all()
item.photos.filter(kind=PhotoKind.REGISTRATION)

# History of one rental
StatusLog.objects.filter(
    target_type=StatusLog.TargetType.RENTAL, target_id=rental.pk
).order_by("changed_at")
```

### 6.4 Writing data

**Changing a status.** Change the row and write the `StatusLog` entry in one transaction. `select_for_update()` locks the row so two managers cannot act on the same rental at once (it has no effect on SQLite, only on PostgreSQL).

```python
from django.db import transaction

with transaction.atomic():
    rental = Rental.objects.select_for_update().get(pk=pk)
    previous = rental.status
    rental.status = RentalStatus.APPROVED
    rental.approved_at = timezone.now()
    rental.approving_manager = request.user
    rental.save()
    StatusLog.objects.create(
        target_type=StatusLog.TargetType.RENTAL,
        target_id=rental.pk,
        previous_status=previous,
        new_status=rental.status,
        changed_by=request.user,
    )
```

If the update can break a database rule (for example a second active rental for the same item), Django raises `IntegrityError`; catch it and show an error message.

**Notifications.**

```python
Notification.objects.create(
    recipient=rental.member,
    type="rental_approved",     # free text; agree on names in the team
    message="Your request was approved.",
    linked_rental=rental,
)
```
