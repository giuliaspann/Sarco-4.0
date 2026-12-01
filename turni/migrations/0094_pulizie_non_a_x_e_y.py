"""X e Y di Sabbia non fanno pulizie (Giulia, 01/12/2026): si tolgono le pulizie automatiche già create per loro e
ancora da fare o segnate «Non eseguita». Le altre pulizie e le richieste fatte a mano restano."""

from django.db import migrations


def togli(apps, schema_editor):
    Pulizia = apps.get_model('turni', 'Pulizia')
    n, _ = (Pulizia.objects.filter(turno__dipendente__nome__in=['X', 'Y'], elemento__isnull=False,
                                   stato__in=['DA_FARE', 'NON_ESEGUITA']).delete())
    print(f'\n  Pulizie tolte a X e Y: {n}')


class Migration(migrations.Migration):
    dependencies = [('turni', '0093_collega_richieste_vecchie')]

    operations = [migrations.RunPython(togli, migrations.RunPython.noop)]
