import os
from django.conf import settings
from django.core.cache import cache


def static_version(request):
    """File stem -> mtime for the ?v= on our scripts and stylesheets; a .js and
    a .css that share a stem share the newer mtime."""
    cache_key = 'static_file_versions'
    version = cache.get(cache_key)
    if version:
        return {'static_version': version}

    version = {}
    base_static = settings.STATIC_ROOT if not settings.DEBUG else os.path.join("core", "static")
    for kind in ("js", "css"):
        dir_path = os.path.join(base_static, "core", kind)
        if os.path.exists(dir_path):
            for entry in os.listdir(dir_path):
                name = os.path.splitext(entry)[0]
                mtime = int(os.path.getmtime(os.path.join(dir_path, entry)))
                version[name] = max(version.get(name, 0), mtime)

    cache.set(cache_key, version, 0 if settings.DEBUG else 3600)
    return {'static_version': version}
