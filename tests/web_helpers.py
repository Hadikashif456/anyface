def post_form(web, path, content_type, body):
    response = web.handle_post(path, content_type, body)
    if response.status == 303:
        return web.handle_get(dict(response.headers)["Location"])
    return response
