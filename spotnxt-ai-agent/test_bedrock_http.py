import os
import json
import urllib.request
import urllib.error

token_full = "bedrock-api-key-YmVkcm9jay5hbWF6b25hd3MuY29tLz9BY3Rpb249Q2FsbFdpdGhCZWFyZXJUb2tlbiZYLUFtei1BbGdvcml0aG09QVdTNC1ITUFDLVNIQTI1NiZYLUFtei1DcmVkZW50aWFsPUFTSUEyRUdTVEZMSVA2Nk0zNFhBJTJGMjAyNjA3MDIlMkZ1cy1lYXN0LTElMkZiZWRyb2NrJTJGYXdzNF9yZXF1ZXN0JlgtQW16LURhdGU9MjAyNjA3MDJUMDgzODMxWiZYLUFtei1FeHBpcmVzPTQzMjAwJlgtQW16LVNlY3VyaXR5LVRva2VuPUlRb0piM0pwWjJsdVgyVmpFQ2thQ1hWekxXVmhjM1F0TVNKSE1FVUNJUUROOXZ6WUVMaDJJcTNjYWUlMkJkemhHSktPU3hoMHJmMSUyQmcwQ0FmTnhiVFV0Z0lnQnFyQWROVkc1ZHk3SjNaWjBvOUlnZW9ZSCUyQkt0Tks4NkxITlVYRzd5OTY0cXp3TUk4diUyRiUyRiUyRiUyRiUyRiUyRiUyRiUyRiUyRiUyRkFSQUFHZ3cyT1RZeU1qWXpOakF3TVRZaURJNjEwT0NTTVU4V2QwU3JnQ3FqQTRYVG9aSG41NSUyRnpPeExZdjFydE5TazJHdmVtUW5UbFdIWE5XbFUwTGUlMkZkYkhnQXJVNXZUdElkc2olMkJmNURzaXdnVkw3Zm5vbkczdDBpY1NyeHZMckk2SHA0Rnl0NWZzUEFFRHduaUdnMzNzU1BwMFElMkZlb01zWFZ1MmJrMjExb1JnVGJHc3dOUDFGUVUxaFNwQnJaY1VpbTg3RG9KRXFSb0JVajUxTTBYbHdHWGp6dkZNJTJCJTJCTlA5JTJCMFhMRnJsb0EwayUyRjVTNFM2dUVjUlJUdFg4VmlSeSUyRlpib2czcVRrTUdUVCUyQnRYWHF4M0taOGZIV2p6a3lrWmJWdnJrU2txUHp5NjNteEc3Nmg0cnVybGFkZ1M4bDA4YTdhaGtXcmxDQmo1d3lnSlpMQjF0V1ZFcTN4YjA4cnBDYmJYMzZFbVNCdHp5Tmg3bW9hVUVJSkdMa0h5UjRiSGcwMGt6TEVQY3VySTIxSEtORlNmc05GU2FhamJLNU5qaDAzbDVpY0NLQm9DUklkJTJGUExXT1phSjdZNDRnWlNiRFpuJTJCU2FrVGxLMjl6eXd6dVdOT0JlREhBZHFDNzhGeFhJeEcwajRUc2F1SVpxcGlNS0pTWGFSSCUyRkFocVVTRm9sdnNLWXJtWnZUa0RHM0xpb0lEMVl2SHE2TlNIZHRXNnJCM3ZYUG1DUjY1UVJLeTJIejFEUmdZQVpvMVpCb0hjb09KRjhRRU1FRTJSWDVCRE5NTjdYaWNjOWhEWU1KRG1sOUlHT3Q0Q0tnQnVRVFVFWFd3aEtkS0ozeUsxT05xeTYyQXVxM3NIQlEzVXlWRGZIRmslMkJ3WEglMkJJTjY3eTIlMkJscDYzMlRjUXMyek43UU5JZllCaXBtSFFLMFlhV0pvUXdCY09XbkJFNzBBWjdVQUxOVVZqd2lNTERxb1d4cSUyQlUxNWxzS04zZmVHd3M0ekpTNWolMkIxYUthNHROS0dFQWtoOHBRQkl2THVmUU9oN0pOSW96bk5KQUxreXB4QlhWTkNYZXozblFpQmhYSVczQkhOOWpJc2JIcFN0b1Q5VW1pN3hyaVpqS3Z0T3FCRWZDNlo3TWlIcmk5YWhJYjlvb0daWWlEcU5JTGlqJTJCYW1nbDMlMkJFOG9aRDY2Qk85JTJGZVdjaUFLWXpGZTJNZzhQR1VuT2hGWmFVQTBMZW5TZzFZTTlTYjF4VHIlMkJpaVI3eEViJTJGVHBXNEVBZWRHJTJCemU3c3RjY1VxMiUyRmNtSCUyRmpQeEVuUnE5MTNRVndobUwyS1pBSkslMkJiJTJCcXNQdUFBOCUyRjdhVTg4RW1Kc1Z4TEpPVUF0WGhwc0tFNFFZcHQlMkJNckZPUjdOQ01MRlR1VFdITE8xQ1k2a2s2JTJGZ2htUk9ZME9ITkZpelY2bmhMb3RGMmVjSG12RnRJJTNEJlgtQW16LVNpZ25hdHVyZT0wZGM2MDViYmE0ZGU3NTM0MDk0Y2ZlODFkZDBiYTcyYmM2ZDZjNDJlYTcxMWUyMGFjODVmMGMxZjFmNTkxMWEwJlgtQW16LVNpZ25lZEhlYWRlcnM9aG9zdCZWZXJzaW9uPTE="

for model_id in ["us.anthropic.claude-sonnet-4-6"]:
    print(f"Testing model: {model_id}")
    url = f"https://bedrock-runtime.us-east-1.amazonaws.com/model/{model_id}/invoke"

    payload = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": 512,
        "temperature": 0.5,
        "messages": [
            {"role": "user", "content": [{"type": "text", "text": "Describe the purpose of a 'hello world' program in one line."}]}
        ]
    }

    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": f"Bearer {token_full}"
    }

    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req) as response:
            result = json.loads(response.read().decode("utf-8"))
            print(f"Success for {model_id}!")
            print(json.dumps(result, indent=2))
    except urllib.error.HTTPError as e:
        print(f"HTTP Error for {model_id}: {e.code} {e.reason}")
        print(e.read().decode("utf-8"))
    except Exception as e:
        print(f"Error for {model_id}: {e}")
    print("-" * 50)
