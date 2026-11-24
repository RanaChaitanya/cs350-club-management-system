# File for documenting responsibility overlap's and functionality dependencies
## Responsibility overlaps
- Person C and D
    - My Rentals Page
        - My Rentals page(SCR-04) - belongs to C, but some buttons on it belong to D
        > | Rental status | Button | URL name (args: rental pk) |
        > |---|---|---|
        > | On Loan | Request return | `returns:request` (exists) |
        > | Return Requested | Cancel return request | `returns:cancel_request` (proposed, POST) |

        At this moment the addresses exist, but the webiste is empty
        
        - Rental Details on MyRentals (FR-HIS-01 + FR-HND-06) 
            - Person C's
                - *(FR-HND-06)*: the member sees the handover photos and the due date in their rental.
            - Person D's
                - *(FR-HIS-01)*: the member sees their rentals with the times of each status change, the handover and check-in photos, the due date and the result. 
                
                The SRS has no separate rental-detail screen, and since both of those requirements are talking about different aspects of the same feature I(Mateusz) propose splitting it the following way:
                
                - C: status, due date, days left or overdue, handover photos and checklist.
                - D: check-in photos and result, plus the timeline of status changes. D provides it as a template C includes. All else on that site is already implemented so after creating the template it should just work.
                    >```django
                    >    {% include "returns/>rental_details.html" with rental=rental %}
                    >```    
    - Restriction status for members(FR-OVD-07): 
        - *FR-OVD-07 (D)*: members can see whether they are restricted, why, and what lifts the restriction. The SRS does not say on which screen. Today a member only finds out when a request is refused (FR-REQ-03, C).
        - *Proposal*: show it at the top of My Rentals (SCR-04, ours), where the overdue rental is listed. D can provide a template C includes:
        >```django
        >{% include "returns/restriction_status.html" with member=request.user %}
        >```  
        If you deide that a better place for it is My Page, then I will drop it.

### Functionality dependencies
This paragraph covers functionalities needed by one person in their part of work, which is in the responsibility split of another. All are proposals, so feel free to make make it your own way, however there already exists code that depends on them(else the project would come to a deadlock between us).

-   Person C and A:
    - Notification creation API:
    Needed to create the notification functionality required for C's part of the project.
        - Proposal:
      ```python
        # notifications/services.py
        def notify(recipient: Member, type: str, message: str, *, rental: Rental | None = None, item: Item | None = None) -> Notification
        
        def notify_managers(type: str, message: str, *, rental: Rental | None = None, item: Item | None = None) -> None
        # all active managers
        ```  
        - C calls `notify` inside its database transactions. It should only write rows; anything with an outside effect (e.g. e-mail) must go through `transaction.on_commit`, otherwise it is sent even when the action is rolled back.
        - `type` values sent by C: `rental_requested`, `rental_approved`, `rental_rejected`, `approval_revoked`, `pickup_expired`, `handover_completed`.
        - Until then: `rentals/integrations.py` creates `Notification` rows directly, with the same signature.

- Person C and person B:
    - Request button on Item Detail (SCR-03) — FR-REQ-01~03
        -   SCR-03 is B's screen but the request itself is C's, therefore the component is already ready and can be included with a line:
        ``` django
        {% include "rentals/request_form.html" with item=item %}
        ```
        
        It posts to rentals:request (/rentals/request/<item_id>/). It already handles validation, errors and the redirect (success -> My Rentals, error -> back to the item detail with a message).
    -   Item status ownership:
        -   Rentals move items between `Available`, `Awaiting Handover` and `On Loan`. B's actions (mark unavailable / repaired) must not overwrite these states. Per FR-ITM-05, "mark unavailable" is allowed only from Available (or from On Loan for lost items, D's case).
        -   C log's every item status change we make in StatusLog (target_type="Item"), so B's item history (FR-HIS-04) can read them.

- Person C and person D:
    -   Restriction check - FR-REQ-03, FR-OVD-04
        ``` python
        # returns/services.py
        def restriction_reason(member: Member, *, now: datetime | None = None) -> str | None
            # None = not restricted; otherwise a user-facing reason that says what lifts the restriction
        ```

        - C calls it when a member requests, when a manager approves and at handover and C show the reason on SCR-08.
        - Until then: `rentals/integrations.py` treats a member as restricted when they have an `On Loan` rental with `due_at` in the past. This does not cover restriction after a Lost rental (FR-OVD-06)`
        - Team agreement: a restricted member's requests can't be approved or handed over; reject, cancel and revoke still work.
    -   What C provides for D (check-in, history):
        - `Rental.due_at`: 23:59:59 KST on the last day. It is never changed after handover.
        - Handover data to compare at check-in: `handed_over_at`, `handover_manager`, photos (`Photo.kind="Handover"`) and checklist rows (`RentalChecklistResult.stage="Handover"`).
        - `rentals:photo` (`/rentals/photos/<photo_pk>/`) serves any rental photo, only to managers and the rental's member (404 for others). It can be reused for check-in and return-request photos.
        - `rentals.services.days_late(due_at, *, requested_at) -> int` (FR-DUE-04): 0 if the return was requested by the due date, otherwise whole KST days late. My Rentals already uses it for `Return Requested` rentals.
        - C assumes `Rental.return_requested_at` holds the time of the **current** return request (overwritten on each new request), so cancelled, rejected or expired requests don't count.

- Backend and Docker/deployment:
    -   Scheduler process (FR-REQ-09):
        - A separate service runs `python manage.py scheduler`, with the same image and environment as the web service. Exactly one instance.
        - Without it approvals never expire after 72 hours, and no other periodic job (e.g. D's reminders and overdue checks) runs either.

- Person C and database schema (Prajwal):
    -   Handover note column (FR-HND-02): a handover record includes "an optional note", but `Rental` has no column for it.
        - Proposal: `Rental.handover_note = TextField(null=True, blank=True)`.
        - Until then: C stores the note as `StatusLog.reason` of the rental's `Approved -> On Loan` entry.

- Whole team:
    -   Lock order (NFR-CON-01): code that locks several rows with `select_for_update` locks them in the order Item -> Rental -> Member. Two parts of the code locking in different orders can deadlock (e.g. C's handover and D's check-in on the same item).
