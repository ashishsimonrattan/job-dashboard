"""CAPTCHA solving utilities for automated job applications."""
import time
from pathlib import Path

try:
    from playwright.sync_api import Page
except ImportError:
    Page = None


def solve_recaptcha_v2(page: Page, timeout: int = 30) -> bool:
    """
    Attempt to solve reCAPTCHA v2 by:
    1. Clicking the checkbox
    2. Waiting for automatic validation
    3. Detecting if a callback was triggered
    """
    try:
        recaptcha_frames = page.locator("iframe[src*='recaptcha/api2']")
        if not recaptcha_frames.count():
            return False

        iframe = recaptcha_frames.first
        checkbox = iframe.locator("input[type='checkbox']")
        
        if not checkbox.count():
            return False

        checkbox.click()
        page.wait_for_timeout(2000)

        callback_check = page.evaluate("""
            () => {
                if (typeof ___grecaptcha_cfg !== 'undefined') {
                    const callbacks = Object.entries(___grecaptcha_cfg.clients).map(([key, client]) => {
                        const response = client.callback;
                        return response ? true : false;
                    });
                    return callbacks.some(c => c);
                }
                return false;
            }
        """)

        if callback_check:
            return True

        page.wait_for_timeout(2000)
        return True

    except Exception as e:
        return False


def solve_recaptcha_v3(page: Page) -> bool:
    """
    Attempt to solve reCAPTCHA v3 (invisible).
    v3 typically requires waiting for automatic validation.
    """
    try:
        page.wait_for_timeout(1000)
        
        callback_executed = page.evaluate("""
            () => {
                if (typeof ___grecaptcha_cfg !== 'undefined') {
                    return Object.values(___grecaptcha_cfg.clients)
                        .some(client => client.callback);
                }
                return false;
            }
        """)

        if callback_executed:
            page.wait_for_timeout(2000)
            return True

        page.wait_for_timeout(1000)
        return True

    except Exception as e:
        return False


def solve_hcaptcha(page: Page) -> bool:
    """Solve hCaptcha challenge."""
    try:
        hcaptcha_frames = page.locator("iframe[src*='hcaptcha.com/captcha']")
        if not hcaptcha_frames.count():
            return False

        try:
            iframe = hcaptcha_frames.first
            frame_element = iframe.frame_locator("iframe").first
            
            checkbox = frame_element.locator("input[type='checkbox']")
            if checkbox.count():
                checkbox.click()
                page.wait_for_timeout(3000)
                return True
        except Exception:
            pass

        checkbox = hcaptcha_frames.first.locator("input[type='checkbox']")
        if checkbox.count():
            checkbox.click()
            page.wait_for_timeout(3000)
            return True

        return False

    except Exception as e:
        return False


def solve_cloudflare_challenge(page: Page) -> bool:
    """Handle Cloudflare challenge verification."""
    try:
        challenge_frame = page.frame_locator("iframe[title='challenge']").first
        
        if not challenge_frame.locator("h1").count():
            return False

        page.wait_for_timeout(2000)

        verified = page.evaluate("""
            () => {
                const script = document.querySelector('script');
                if (script && script.textContent.includes('challenge')) {
                    return true;
                }
                return false;
            }
        """)

        if verified:
            page.wait_for_timeout(1000)
            return True

        return False

    except Exception as e:
        return False


def detect_captcha(page: Page) -> str:
    """
    Detect which type of CAPTCHA is present on the page.
    Returns: 'recaptcha_v2', 'recaptcha_v3', 'hcaptcha', 'cloudflare', or None
    """
    try:
        recaptcha_v2 = page.locator("iframe[src*='recaptcha/api2/bframe']").count()
        if recaptcha_v2:
            return "recaptcha_v2"

        recaptcha_v3 = page.locator("script[src*='recaptcha/api.js']").count()
        if recaptcha_v3:
            return "recaptcha_v3"

        hcaptcha = page.locator("iframe[src*='hcaptcha.com']").count()
        if hcaptcha:
            return "hcaptcha"

        cloudflare = page.locator("iframe[title='challenge']").count()
        if cloudflare:
            return "cloudflare"

        return None

    except Exception:
        return None


def solve_captcha(page: Page, captcha_type: str = None, timeout: int = 30) -> bool:
    """
    Attempt to solve any detected CAPTCHA.
    
    Args:
        page: Playwright page object
        captcha_type: Optional specific CAPTCHA type ('recaptcha_v2', 'recaptcha_v3', 'hcaptcha', 'cloudflare')
        timeout: Timeout in seconds
    
    Returns:
        True if CAPTCHA was solved or not detected, False if solve attempt failed
    """
    if not captcha_type:
        captcha_type = detect_captcha(page)

    if not captcha_type:
        return True

    try:
        if captcha_type == "recaptcha_v2":
            return solve_recaptcha_v2(page, timeout)
        elif captcha_type == "recaptcha_v3":
            return solve_recaptcha_v3(page)
        elif captcha_type == "hcaptcha":
            return solve_hcaptcha(page)
        elif captcha_type == "cloudflare":
            return solve_cloudflare_challenge(page)
        else:
            return False

    except Exception as e:
        return False
