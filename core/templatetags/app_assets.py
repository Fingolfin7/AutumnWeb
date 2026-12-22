from django import template
from django.utils.html import format_html, format_html_join

from core.spa import SERVER_PAGES_ENTRY, asset_tags

register = template.Library()


@register.simple_tag
def page_styles():
    """The React app's styles, for the pages Django renders itself."""
    assets = asset_tags(SERVER_PAGES_ENTRY)
    if not assets:
        return ""
    if assets["dev"]:
        return format_html('<script type="module" src="{}"></script>', assets["scripts"][0])
    return format_html_join("\n", '<link rel="stylesheet" href="{}">', ((href,) for href in assets["styles"]))
