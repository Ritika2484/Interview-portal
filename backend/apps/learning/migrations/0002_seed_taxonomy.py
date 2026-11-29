from django.db import migrations

from apps.learning.taxonomy_v1 import SKILLS, TOPICS


def seed(apps, schema_editor):
    database = schema_editor.connection.alias
    topics = apps.get_model("learning", "Topic").objects.db_manager(database)
    skills = apps.get_model("learning", "Skill").objects.db_manager(database)
    for key, label, knowledge_topic in TOPICS:
        topics.update_or_create(
            key=key, defaults={"label": label, "knowledge_topic": knowledge_topic}
        )
    for order, (key, topic, label, aliases, prompt, _) in enumerate(SKILLS):
        skills.update_or_create(
            key=key,
            defaults=dict(
                topic_id=topic,
                label=label,
                aliases=aliases,
                practice_prompt=prompt,
                order=order,
            ),
        )
    for key, _, _, _, _, prerequisites in SKILLS:
        skills.get(pk=key).prerequisites.set(prerequisites)


class Migration(migrations.Migration):
    dependencies = [("learning", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
