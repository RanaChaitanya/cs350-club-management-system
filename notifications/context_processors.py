def unread_notifications(request):
    if not request.user.is_authenticated:
        return {"unread_notification_count": 0}

    count = request.user.notifications.filter(read_at__isnull=True).count()

    return {"unread_notification_count": count}