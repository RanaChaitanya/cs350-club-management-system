# Frontend Integration Guide

## Overview

The frontend is built using Django templates, Bootstrap 5.3.3, Bootstrap Icons, and HTMX.

The design system, shared layout, navigation, routing, and reusable UI components are complete. The remaining business logic and database integration will be implemented by the respective feature owners.

## 1. Project Structure

The main frontend files are organized as follows:

- `templates/base.html`: Main layout shared across all pages
- `templates/components/`: Reusable UI components
- `static/css/app.css`: Global styling and design system
- `static/js/photo_input.js`: Photo upload functionality
- `<app>/templates/<app>/`: Templates for each feature
- `<app>/views.py`: Views for each feature
- `<app>/urls.py`: URL routing

All page templates should extend `base.html`.

Example:

```html
{% extends "base.html" %}

{% block title %}Items | Club Equipment{% endblock %}

{% block content %}
    <h1 class="page-title mb-4">Items</h1>
{% endblock %}
```

## 2. Design System

The primary accent color is `#6B4E71`, with the remaining colors, spacing, typography, and component styling defined in `static/css/app.css`.

Use the existing Bootstrap and custom CSS classes where possible to maintain consistency across pages. Avoid introducing unnecessary styles or duplicate components.

All UI text should be in English.

## 3. Navigation and Roles

Navigation is separated based on the user's role.

**Members:** Items, My Rentals, My Page, Notifications

**Managers:** Items, Manage, My Page, Notifications

Managers can also use every member page, while members cannot access management pages (SRS, Screen Requirements). This is enforced through the following mixins:

- `ManagerRequiredMixin` (`core.permissions`): Manager-only pages
- `LoginRequiredMixin` (`django.contrib.auth.mixins`): Member pages, accessible to both roles

Navigation highlighting uses the `active_nav` variable, with the following values:

| Value | Page |
|---|---|
| `items` | Items |
| `rentals` | My Rentals |
| `profile` | My Page |
| `manage` | Manage |
| `notifications` | Notifications |

For example, a manager page should include:

```python
extra_context = {"active_nav": "manage"}
```

Note that hiding a navigation link does not replace backend permission checks.

## 4. Pages and Routes

The routes below have been set up, although some pages still contain placeholders.

| Access | Page | Route |
|---|---|---|
| Shared | Items | `/items/` |
| Shared | Item Detail | `/items/<int:pk>/` |
| Shared | My Page | `/accounts/me/` |
| Shared | Notifications | `/notifications/` |
| Member | My Rentals | `/rentals/my/` |
| Member | Return Request | `/returns/<int:pk>/request/` |
| Manager | Manage Dashboard | `/manage/` |
| Manager | Rental Requests | `/rentals/manage/` |
| Manager | Item Management | `/items/manage/` |
| Manager | Handover | `/rentals/<int:pk>/handover/` |
| Manager | Check-in | `/returns/check-in/` |
| Manager | Overdue | `/returns/overdue/` |
| Manager | Rental History | `/returns/history/` |
| Manager | Member Management | `/accounts/members/` |

Authentication routes:

- Login: `/accounts/login/`
- Logout: `/accounts/logout/`
- Signup: `/accounts/signup/`

Use Django's `{% url %}` tag when linking between pages rather than hardcoding URLs.

## 5. Reusable Components

Four reusable components have been implemented in `templates/components/`.

### 5.1 Status Badge

**File:** `status_badge.html`

Displays an item's current status using the corresponding text and color.

```django
{% include "components/status_badge.html" with status=item.status %}
```

Supported statuses are Available, Awaiting Handover, On Loan, Awaiting Check-in, and Unavailable. Other values use the default badge style.

### 5.2 Confirmation Modal

**File:** `confirm_modal.html`

A reusable Bootstrap modal for actions requiring confirmation, such as rejecting a request or marking an item unavailable.

Parameters:

- Required: `modal_id`, `modal_title`, `modal_message`
- Optional: `confirm_label`, `cancel_label` (default "Cancel"), `danger`, `action_url`

Example:

```django
{% include "components/confirm_modal.html" with modal_id="confirmAction" modal_title="Confirm action?" modal_message="Continue with this action?" confirm_label="Confirm" %}
```

Use Bootstrap's `data-bs-toggle` and `data-bs-target` attributes to open the modal.

The confirmation button remains disabled if no `action_url` is provided. Each modal should also have a unique ID.

### 5.3 Photo Upload

**Files:** `photo_input.html`, `static/js/photo_input.js`

Supports selecting photos, camera capture on supported devices, image previews, removal, and client-side validation.

```django
{% include "components/photo_input.html" with photo_id="item-photos" min_photos=1 %}
```

Parameters:

- `photo_id`: Unique identifier for the input
- `min_photos`: Minimum number of photos (0 or 1)
- `photo_field_name`: Input field name, defaults to `photos`

The component supports up to five JPEG, PNG, or WebP images, with a maximum size of 10 MiB per image.

When integrating it into a form, make sure the form uses `method="post"` and `enctype="multipart/form-data"`.

Backend validation is still required even though the component already performs frontend validation.

### 5.4 Notification Badge

**File:** `notification_badge.html`

Displays the notification bell and unread notification count.

```django
{% include "components/notification_badge.html" %}
```

The unread count is retrieved through `notifications/context_processors.py`. The badge only appears when there are unread notifications, with the displayed count capped at `99+`.

## 6. Remaining Implementation

The frontend foundation currently covers the shared UI, routing, templates, reusable components, and initial role-based access control.

Features still need to be implemented, this includes database queries, form submission, validation, status transitions, notifications, and error handling.

When implementing these features, reuse the existing components and styling instead of creating separate versions for each one.