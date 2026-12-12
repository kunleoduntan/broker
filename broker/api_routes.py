"""Hook ``api_routes_provider``: registers the insured portal data and the website request forms."""


def install_routes(app, scope, run):
    from broker import portal_service
    portal_service.register()
