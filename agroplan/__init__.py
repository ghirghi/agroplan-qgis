"""AgroPlan QGIS plugin. Importing the package does not require QGIS."""


def classFactory(iface):
    from .plugin import AgroPlanPlugin
    return AgroPlanPlugin(iface)
