import io
import json
import socket
import subprocess
import time
import requests
from PIL import Image

HF_HOST = "router.huggingface.co"
R8_API = "https://api.replicate.com/v1"

_HF_FALLBACK_IP = None
_ORIG_GETADDRINFO = socket.getaddrinfo

HF_MODELS = {
    "FLUX.1-schnell": {
        "id": "black-forest-labs/FLUX.1-schnell",
        "style": "Fast, good quality",
    },
    "Stable Diffusion 3 Medium": {
        "id": "stabilityai/stable-diffusion-3-medium-diffusers",
        "style": "Versatile, solid quality",
    },
}

R8_MODELS = {
    "FLUX.1-schnell": {
        "owner": "black-forest-labs",
        "name": "flux-schnell",
        "style": "Fast, excellent quality",
    },
    "SDXL": {
        "owner": "stability-ai",
        "name": "sdxl",
        "style": "Solid all-rounder",
    },
    "SDXL Lightning 4step": {
        "owner": "bytedance",
        "name": "sdxl-lightning-4step",
        "style": "Ultra fast, decent quality",
    },
}


def _resolve_host_fallback(hostname):
    for cmd in [
        ['nslookup', hostname, '8.8.8.8'],
        ['host', hostname, '8.8.8.8'],
        ['dig', '@8.8.8.8', hostname, '+short'],
    ]:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            for line in r.stdout.splitlines():
                line = line.strip()
                if line.count('.') == 3 and all(p.isdigit() for p in line.split('.')):
                    return line
            if 'has address' in r.stdout:
                for line in r.stdout.splitlines():
                    if 'has address' in line:
                        ip = line.split('has address')[-1].strip()
                        if ip.count('.') == 3:
                            return ip
        except Exception:
            continue
    return None


def _activate_fallback_ip(hostname, ip):
    def _patched_gethostbyname(host, *args, **kwargs):
        if host == hostname:
            host = ip
        return _ORIG_GETADDRINFO(host, *args, **kwargs)
    socket.getaddrinfo = _patched_gethostbyname


def _hf_generate(api_key, model_id, prompt, negative="", guidance=7.5, steps=20):
    global _HF_FALLBACK_IP

    headers = {"Authorization": f"Bearer {api_key}"}
    payload = {
        "inputs": prompt,
        "parameters": {
            "negative_prompt": negative,
            "guidance_scale": guidance,
            "num_inference_steps": steps,
            "target_size": {"width": 512, "height": 512},
        },
    }
    url = f"https://{HF_HOST}/hf-inference/models/{model_id}"

    if not _HF_FALLBACK_IP:
        try:
            socket.gethostbyname(HF_HOST)
        except Exception:
            ip = _resolve_host_fallback(HF_HOST)
            if ip:
                _activate_fallback_ip(HF_HOST, ip)
                _HF_FALLBACK_IP = ip

    last_err = None

    for attempt in range(3):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=120)
        except requests.exceptions.ConnectionError as e:
            last_err = e
            if attempt < 2:
                time.sleep((attempt + 1) * 2)
                continue
            raise RuntimeError(
                f"Can't reach Hugging Face API — check your internet connection "
                f"or DNS settings. {e}"
            )

        if resp.status_code == 503:
            time.sleep(resp.json().get("estimated_time", 5))
            continue

        if resp.status_code != 200:
            detail = resp.json().get("error", str(resp.status_code)) if resp.text else str(resp.status_code)
            raise RuntimeError(f"Hugging Face API: {detail}")

        img = Image.open(io.BytesIO(resp.content))
        return img

    raise RuntimeError(f"Hugging Face API: still unavailable after retries — {last_err}")


def _r8_generate(api_key, owner, name, prompt, negative="", guidance=7.5, steps=20):
    headers = {
        "Authorization": f"Token {api_key}",
        "Content-Type": "application/json",
    }
    body = {
        "input": {
            "prompt": prompt,
            "negative_prompt": negative,
            "guidance_scale": guidance,
            "num_inference_steps": steps,
            "width": 512,
            "height": 512,
        }
    }
    resp = requests.post(
        f"{R8_API}/models/{owner}/{name}/predictions",
        headers=headers,
        json=body,
        timeout=30,
    )
    if resp.status_code != 201:
        detail = resp.json().get("detail", str(resp.status_code)) if resp.text else str(resp.status_code)
        raise RuntimeError(f"Replicate API: {detail}")

    data = resp.json()
    prediction_url = data["urls"]["get"]

    for _ in range(60):
        time.sleep(2)
        resp = requests.get(prediction_url, headers=headers, timeout=30)
        data = resp.json()
        if data["status"] == "succeeded":
            image_url = data["output"]
            if isinstance(image_url, list):
                image_url = image_url[0]
            img_resp = requests.get(image_url, timeout=30)
            img = Image.open(io.BytesIO(img_resp.content))
            return img
        elif data["status"] == "failed":
            raise RuntimeError(f"Replicate: generation failed")
    raise RuntimeError("Replicate: timed out waiting for generation")


def generate(prompt, provider="huggingface", api_key=None, model_key=None, **kwargs):
    if not api_key:
        raise ValueError("API key is required")

    if provider == "huggingface":
        if model_key not in HF_MODELS:
            model_key = list(HF_MODELS.keys())[0]
        model = HF_MODELS[model_key]
        return _hf_generate(api_key, model["id"], prompt, **kwargs)

    elif provider == "replicate":
        if model_key not in R8_MODELS:
            model_key = list(R8_MODELS.keys())[0]
        model = R8_MODELS[model_key]
        return _r8_generate(api_key, model["owner"], model["name"], prompt, **kwargs)

    else:
        raise ValueError(f"Unknown provider: {provider}")


def list_models(provider="huggingface"):
    if provider == "huggingface":
        return {k: v["style"] for k, v in HF_MODELS.items()}
    elif provider == "replicate":
        return {k: v["style"] for k, v in R8_MODELS.items()}
    return {}
