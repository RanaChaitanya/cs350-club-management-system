# Accounts, invitations, and manager workflow

Implemented December 5, 2026 against Team15_SRS.pdf §3.2.1, page 8,
FR-ACC-01–08, and the client's clarification of §1.2, §2.3, §2.5, and §2.6.

## One independent club

The installer creates the first manager using `createsuperuser`. That
manager issues invitations for this database only. Registration always
creates an ordinary member; a manager can later promote that person.
Another club installs its own copy, creates its own first manager, and
issues its own invitations. There is no club selector or shared identity.

## Requirements and behavior

| SRS requirement | Implemented behavior |
| --- | --- |
| FR-ACC-01 | Managers issue random eight-character alphanumeric codes with an optional invitee note. Expiry is exactly seven days after `issued_at`. Collisions are retried without overwriting earlier codes. |
| FR-ACC-02 | Issued codes show issuer, note, issue/expiry dates, effective status, and who used them. Unused and expired codes can be cancelled; used codes cannot. Expiry is calculated from the timestamp on every check, without waiting for a scheduler. |
| FR-ACC-03 | Registration requires a valid code, unique user ID, name, contact number, and matching passwords that pass Django's configured validation. Missing, unknown, expired, used, and cancelled codes are rejected with an explanation. Saving the member and consuming the code happen in one transaction. |
| FR-ACC-04 | Existing user-ID/password login and POST logout remain; the login page now links to registration. |
| FR-ACC-05 | Manager screens and mutation endpoints require an active manager. Role changes apply to existing sessions on their next request. |
| FR-ACC-06 | Managers grant/revoke the role for other active members, with a confirmation page. Self role changes are refused. Competing account changes lock manager and target rows and recheck the actor, so another manager cannot use an old authorization to remove the final manager. |
| FR-ACC-07 | Managers deactivate other members only when they have no Approved, On Loan, or Return Requested rentals. Deactivation records its timestamp, blocks new login and existing sessions on their next request, and preserves past rentals. Requested does not block deactivation; those requests remain visible but cannot be approved for an inactive member. |
| FR-ACC-08 | My Page edits the current user's contact number and links to password change. Password change requires the old password, preserves the current session, and invalidates other sessions on their next request. |

Deactivation is not deletion. No reactivation, forgotten-password recovery,
email invitations, or cross-club account sharing has been introduced. The
SRS does not specify those workflows. Passwords are stored using Django's
configured password hasher, never as plain text.

## How the code fits together

1. `accounts/urls.py` maps a browser URL to a **view**, the Python code that
   handles that request. Views in `accounts/views.py` render forms on GET,
   validate submitted data on POST, then redirect after success.
2. `accounts/forms.py` validates fields and uses Django's user-creation
   and password-change forms. Users cannot submit a role or another user's
   ID through the contact form. Contact/password saves update only their
   own field, preserving concurrent manager changes.
3. `accounts/services.py` contains the business rules. A **transaction**
   either commits all related writes or rolls them all back. PostgreSQL
   row locks stop two requests from consuming a code or changing protected
   account state at the same time. Manager/target locks use consistent
   primary-key order and `NO KEY UPDATE` so foreign-key inserts are not
   unnecessarily blocked. Membership is small within a single club; only
   active managers and the affected accounts are locked for role changes.
4. `accounts/templates/accounts/` renders the results as HTML. Member search
   and active/deactivated filters run in the database. Both lists show 20
   records per page. Confirmation pages show the specific account/code;
   visiting a link alone never changes it. POST forms require Django's
   CSRF token, which protects against another site submitting an action
   using your logged-in browser.

Additional integration changes:

- `core/admin.py`: member records are view-only in Django admin; add,
  edit, delete, and bulk-delete cannot bypass account rules. Use the club
  management screens for changes and the installer command for bootstrap.
- `core/permissions.py`: the shared manager check also requires `is_active`.
- `rentals/services.py`: new rental requests refuse inactive members;
  approval locks and rechecks the requesting member before saving. This
  coordinates approval with deactivation: either approval wins and blocks
  deactivation, or deactivation wins and blocks approval.
- Existing models already store all required fields. No schema migration,
  Docker configuration change, or application-data reset is required.

## Start and run automated checks

### Exact changed-file inventory

| File | Change |
| --- | --- |
| `accounts/services.py` | Added invitation issuance, effective expiry, cancellation, atomic registration, and guarded role/deactivation operations. |
| `accounts/forms.py` | Retained note validation; added signup, contact, password-change, and stale-state confirmation forms. |
| `accounts/views.py` | Replaced signup/profile placeholders; connected services, member search/filter/pagination, invitation list, and confirmation/password views. Moved issuance logic into services. |
| `accounts/urls.py` | Added password-change, invitation-cancellation, and member-action routes. |
| `accounts/templates/accounts/login.html` | Added invitation signup link. |
| `accounts/templates/accounts/signup.html` | Replaced unavailable message with validated registration form and one-club explanation. |
| `accounts/templates/accounts/members.html` | Extended issuance screen with invitation history, cancellation, member search/filter/pages, counts, and role/deactivation controls. |
| `accounts/templates/accounts/my_page.html` | Added contact editing and password-change link while retaining restriction status and logout. |
| `accounts/templates/accounts/form_fields.html` | Added shared field, validation error, and help-text rendering. |
| `accounts/templates/accounts/confirm_action.html` | Added reusable account/invitation confirmation screen. |
| `accounts/templates/accounts/password_change.html` | Added old/new password form. |
| `core/admin.py` | Made Member administration view-only and disabled mutation/bulk actions. |
| `core/permissions.py` | Added active-account condition to shared manager permission helper. |
| `rentals/services.py` | Refused requests from inactive members and coordinated approval with deactivation through the member row lock. |
| `accounts/tests/conftest.py` | Added isolated member/item fixtures and a fast password hasher used only in account tests. |
| `accounts/tests/test_invitations.py` | Retained earlier issuance tests and updated the random-code patch target to its new service location. |
| `accounts/tests/test_workflow.py` | Added HTTP/service tests for onboarding, invalid input, role access, deactivation, history, profile/password/session behavior, and admin restrictions. |
| `accounts/tests/test_concurrency.py` | Added five PostgreSQL-only race cases with separate database connections. |
| `README.md` | Added discoverable single-club setup, first-manager onboarding, and links to account/HTTPS guides. |
| `documentation/README.md` | Added account-guide link. |
| `documentation/accounts.md` | Added this SRS mapping, implementation explanation, file inventory, and verification procedure. |

### Commands

Run from the repository root:

```sh
docker compose up --build -d
docker compose ps -a
docker compose exec web python manage.py check
```

Expect `db` healthy, `web` and `scheduler` running, `migrate` exited with
code 0, and no Django system-check issues. The rebuild is required because
the Dockerfile copies source into the image; Compose does not mount your
source directory into the running container.

Run the complete automated suite in a disposable container:

```sh
docker compose run --rm -e MEDIA_ROOT=/tmp/club-management-tests web sh -ec 'python -m pip install --no-cache-dir -r requirements-dev.txt && python -m pytest -q'
```

This installs test tools only in the temporary container, uses pytest's
separate PostgreSQL test database, and directs test uploads to temporary
storage. It should finish with no failures. For a shorter account-focused
run, replace `python -m pytest -q` with:

```sh
python -m pytest -q accounts/tests core/tests/test_permissions.py rentals/tests/test_services.py rentals/tests/test_concurrency.py
```

The five new PostgreSQL concurrency cases test simultaneous signup with one
code, signup versus cancellation, mutual manager demotion, mutual manager
deactivation, and approval versus deactivation. SQLite skips these cases
because it does not implement PostgreSQL row locks.

## Browser verification

Use a normal browser window for the manager and a private/incognito window
for members. Separate windows must use separate browser sessions; two
ordinary tabs normally share the same login. Use disposable test members
and an available test item for this checklist.

1. **First manager:** if this is a fresh database, run
   `docker compose exec web python manage.py createsuperuser` once. If you
   already have a manager, use that login instead. Open
   <http://localhost:8000/accounts/login/>.
2. **Issue:** as manager, open **Manage → Members & Invitations**. Enter
   `Account workflow test` as the invitee note and press **Issue invitation**.
   Expect an eight-character code, `Unused`, your user ID as issuer, and an
   expiry seven days after issuance. Refresh: no extra code should appear.
3. **Sign up:** in the private window, open the login page and choose
   **Sign up with an invitation**. First submit a missing or invalid code:
   registration must fail. Then enter the issued code, a new user ID such
   as `workflow-member-a`, a name, contact number, and matching strong
   passwords. Expect success and a return to login. No manager role is
   offered on registration.
4. **Single use:** try to sign up another user with that same code before
   logging in. Expect an already-used error. In the manager window refresh:
   the code is `Used` with the first member's ID and use timestamp.
5. **Cancel:** issue a second code, choose **Cancel invitation**, and first
   choose **Go back**. It must remain unused. Open the confirmation again
   and confirm: expect `Cancelled`. Attempt registration with that code
   and a different user ID: expect a cancelled-code error. Used invitations
   must have no cancellation action. Automated tests cover expiry at the
   exact seven-day boundary so you do not need to wait seven days.
6. **Member access:** log in as `workflow-member-a` in the private window.
   Expect no Manage navigation. Type
   <http://localhost:8000/accounts/members/> directly: expect HTTP 403
   (forbidden). Return to My Page.
7. **Contact and password:** change the contact number, save, and refresh:
   expect the new number. Choose **Change password**, submit a wrong old
   password, and expect refusal. Then use the correct old password and a
   strong matching new pair. Expect success while staying logged in.
   Log out: the old password must fail and the new password must work.
   If you had a third independently logged-in browser session, its next
   protected request must require login again.
8. **Promote:** in the manager window, search for `workflow-member-a`.
   Choose **Grant manager role**, verify the account shown, and confirm.
   Refresh the private window: Manage must now appear, and Members &
   Invitations must open successfully without a new login.
9. **Revoke:** in the original manager window, choose **Revoke manager
   role** for that member and confirm. Refresh the private window:
   management access must be gone; the direct management URL returns 403.
   Your original manager has no self-revoke/deactivate buttons. Forged
   self-change POSTs are also refused (covered by automated tests).
10. **Active-rental protection:** as the member, request an available test
    item. As manager, approve it through the existing rental workflow.
    Members & Invitations must show one active rental and explain that it
    must be closed before deactivation. For a stale-page check, open a
    deactivation confirmation while the request is still Requested, then
    approve it in another manager tab and submit the old confirmation:
    the server must refuse. Automated tests cover Approved, On Loan, and
    Return Requested independently.
11. **Deactivate:** revoke that test approval so no active rental remains.
    Open **Deactivate member**, check the account, and confirm. The member
    disappears from the default Active list. Select **Deactivated** or
    **All** and search again: expect the member, timestamp, and no mutation
    buttons. The member's next protected request must require login; their
    password must no longer log them in. Existing rental/history records
    must still exist. Use another disposable member if testing the
    Requested-only case: deactivation is allowed, but approval afterward
    must fail with a deactivated-requester message.
12. **Persistence:** run `docker compose down` followed by
    `docker compose up --build -d`. Sign in as the original manager and
    confirm invitations, role changes, and deactivated records remain.
    Do not add `-v` to `down`, because that removes stored volumes.

The current session's execution results and any remaining runtime limits
are recorded in the ongoing development log.
