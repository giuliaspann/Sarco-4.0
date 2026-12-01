"""Richiesta #51 (Giulia, 01/12/2026): Genna Desirée e Spanò Alessandra diventano «Ufficio» come gli altri 8 della
versione desktop (turni, accessi, richieste da approvare). Le credenziali le crea Giulia da Gestione accessi: quando
lo farà, l'accesso nasce già da ufficio."""

from django.db import migrations

NOMI = ["GENNA DESIRE'E", "SPANO' ALESSANDRA MARINA"]


def avanti(apps, schema_editor):
    Dipendente = apps.get_model('turni', 'Dipendente')
    Permission = apps.get_model('auth', 'Permission')
    perm = Permission.objects.filter(codename='approva_richieste', content_type__app_label='turni').first()
    for dip in Dipendente.objects.filter(nome__in=NOMI):
        mansioni = [m for m in (dip.mansione or '').split(',') if m and m != 'OPERAIO']
        if 'UFFICIO' not in mansioni:
            mansioni.append('UFFICIO')
        dip.mansione = ','.join(mansioni)
        if dip.ruolo_app not in ('RESP_TURNI', 'DIREZIONE', 'AMMINIS'):
            dip.ruolo_app = 'RESP_TURNI'
        dip.save(update_fields=['mansione', 'ruolo_app'])
        u = dip.utente
        if u is not None and not u.is_superuser:
            u.is_staff = True
            u.save(update_fields=['is_staff'])
            if perm is not None:
                u.user_permissions.add(perm)


class Migration(migrations.Migration):
    dependencies = [
        ('turni', '0097_foto_anticipate'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [migrations.RunPython(avanti, migrations.RunPython.noop)]
