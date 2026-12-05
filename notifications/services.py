from core.models import Item, Member, Notification, Rental, RoleType


def notify(
    recipient: Member,
    type: str,
    message: str,
    *,
    rental: Rental | None = None,
    item: Item | None = None,
) -> Notification:
    return Notification.objects.create(
        recipient=recipient, type=type, message=message, linked_rental=rental, linked_item=item
    )


def notify_managers(
    type: str,
    message: str,
    *,
    rental: Rental | None = None,
    item: Item | None = None,
) -> None:
    manager_ids = Member.objects.filter(role=RoleType.MANAGER, is_active=True).values_list(
        "pk", flat=True
    )
    Notification.objects.bulk_create(
        Notification(
            recipient_id=manager_id,
            type=type,
            message=message,
            linked_rental=rental,
            linked_item=item,
        )
        for manager_id in manager_ids
    )
