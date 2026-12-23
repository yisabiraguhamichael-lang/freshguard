from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0002_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='fooditem',
            name='image',
            field=models.FileField(
                blank=True,
                help_text='Photo of this food captured when it was identified.',
                null=True,
                upload_to='food-images/',
            ),
        ),
    ]
