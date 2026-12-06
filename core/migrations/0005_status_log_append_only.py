from django.db import migrations


def protect_status_log(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute("""
        CREATE FUNCTION reject_status_log_change() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Status logs are append-only' USING ERRCODE = '23000';
        END;
        $$;
    """)
    schema_editor.execute("""
        CREATE TRIGGER status_log_append_only
        BEFORE UPDATE OR DELETE ON status_log
        FOR EACH ROW EXECUTE FUNCTION reject_status_log_change();
    """)


def unprotect_status_log(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP TRIGGER status_log_append_only ON status_log;")
        schema_editor.execute("DROP FUNCTION reject_status_log_change();")


class Migration(migrations.Migration):
    dependencies = [("core", "0004_rental_lost_settled_at_rental_lost_settled_by_and_more")]
    operations = [migrations.RunPython(protect_status_log, unprotect_status_log)]
