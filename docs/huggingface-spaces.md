# Hugging Face Spaces

[Hugging Face Spaces](https://huggingface.co/docs/hub/spaces) puts a small tool online with a public link. A Docker Space runs anything that listens on a port, so an anyface web form and REST API fit in one. [Docker and Caddy](deploy.md) covers running on your own server; this page only covers what is different on Spaces.

The files live in [`examples/huggingface-space`](https://github.com/Tejo0507/anyface/tree/main/examples/huggingface-space), and CI builds and checks the image on every change.

## 1. Create the Space

On huggingface.co, choose **New Space**, pick **Docker** as the SDK and **Blank** as the template, and create it. A Space is a git repository, so you can add the files on the website or clone it and push.

## 2. Add three files

The Space's `README.md` starts with a header that tells Spaces how to run it. `sdk: docker` and `app_port: 7860` are the parts that matter:

```markdown title="README.md"
--8<-- "examples/huggingface-space/README.md"
```

The tool itself:

```python title="app.py"
--8<-- "examples/huggingface-space/app.py"
```

And the Dockerfile:

```dockerfile title="Dockerfile"
--8<-- "examples/huggingface-space/Dockerfile"
```

- Spaces send traffic to port 7860, so the app listens there, on `0.0.0.0`.
- Spaces run the container as user 1000, so the Dockerfile creates that user.
- Spaces send requests with the Space's own host name, such as `you-word-count.hf.space`. A public bind (`--host 0.0.0.0`) accepts any host name, so there is nothing to configure for it.

## 3. Add the token as a secret

In the Space's **Settings**, under **Variables and secrets**, add a **secret** named `ANYFACE_TOKEN`, with a long random value:

```bash
python -c "import secrets; print(secrets.token_urlsafe())"
```

Spaces pass secrets to the container as environment variables, which is where `--token-env` reads it. Use a secret, not a variable: variables are visible to anyone who can see the Space. If the secret is missing, anyface refuses to start, and the Space's logs say why.

For a tool that anyone may use, such as a public demo, leave out `--token-env` and the secret. anyface then prints a warning in the logs that the server is public without a token, which is what you want in that case.

## 4. Open it

Spaces build the image and start it, and the **Logs** tab shows the build and anyface's startup line. Then open the Space's direct address:

```text
https://<your-name>-<space-name>.hf.space
```

The web form is at `/`, the REST API is under `/api`, and its docs are at `/api/docs`.

!!! note "Use the direct address, not the Space page"
    The Space page on huggingface.co shows the app inside a frame. anyface refuses to be shown in a frame on another site, to protect against clickjacking, so the framed view stays blank. The direct `.hf.space` address shows the form, and it is also where the login cookie works.

## Calling the API

```bash
curl -X POST https://<your-name>-<space-name>.hf.space/api/word_count \
     -H "Authorization: Bearer $ANYFACE_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"text": "one two three"}'
```

## Good to know

- Free Spaces go to sleep after a while without visits, and the first visit after that waits for the container to start again.
- Uploads and other files written by the app disappear when the Space restarts. anyface deletes uploads by itself when the server stops.
- A private Space only answers people logged in to Hugging Face who can see it, on top of anyface's own token.
