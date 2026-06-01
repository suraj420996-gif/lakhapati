from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('game', '0002_alter_bet_number_alter_gameround_result_number'),
    ]

    operations = [
        migrations.AlterField(
            model_name='bet',
            name='bet_type',
            field=models.CharField(
                choices=[
                    ('color', 'Color'),
                    ('number', 'Number'),
                    ('combo', 'Color + Number'),
                    ('big', 'Big'),
                    ('small', 'Small'),
                ],
                max_length=10,
            ),
        ),
    ]
