# Automated CAPTCHA Solving & Application Filling

## Overview

The job dashboard now includes **automatic CAPTCHA detection and solving** capabilities, plus enhanced form-filling automation. The system can handle:

- ✅ **reCAPTCHA v2** (Checkbox verification)
- ✅ **reCAPTCHA v3** (Invisible verification)
- ✅ **hCaptcha** (Alternative CAPTCHA service)
- ✅ **Cloudflare Challenge** (Browser verification)

## How It Works

### Application Flow

1. **Resume Generation** → Tailors a one-page résumé for the specific job
2. **Form Discovery** → Loads the application page and identifies all form fields
3. **CAPTCHA Detection** → Checks if a CAPTCHA is present on the page
4. **CAPTCHA Solving** → Automatically attempts to solve detected CAPTCHAs
5. **Form Filling** → Pre-fills form fields with profile data from `profile.json`
6. **Submission** → Clicks Submit and waits for confirmation

### CAPTCHA Detection & Solving

The system detects CAPTCHAs by looking for:
- reCAPTCHA iframe elements
- hCaptcha iframe elements  
- Cloudflare challenge frames

When detected, it attempts to solve them using:
- **reCAPTCHA v2**: Clicking the checkbox and waiting for automatic validation
- **reCAPTCHA v3**: Waiting for automatic invisible validation
- **hCaptcha**: Clicking the checkbox and waiting for verification
- **Cloudflare**: Waiting for browser-based verification

## Configuration

### In `settings.json`

```json
{
  "auto_submit": true,  // Set to false to review before submitting
  "poll_seconds": 60,   // How often to check for new jobs
  ...
}
```

### In `profile.json`

Fill in your profile data to enable automatic form pre-filling:

```json
{
  "first_name": "Ashish",
  "last_name": "Simon Rattan",
  "email": "your@email.com",
  "phone": "+91 XXXXX XXXXX",
  "linkedin": "https://linkedin.com/in/...",
  "github": "https://github.com/...",
  "location": "Bengaluru, Karnataka, India",
  "current_company": "...",
  "current_title": "...",
  "school": "...",
  "degree": "...",
  "graduation_year": "2025",
  "years_experience": "1",
  "notice_period": "Immediate",
  "current_ctc": "15 LPA",
  "expected_ctc": "20 LPA",
  "work_authorization_india": "Yes",
  "requires_sponsorship": "No",
  "accept_privacy_acknowledgements": true,
  "decline_voluntary_disclosures": true
}
```

## Form Field Matching

The system automatically identifies and fills form fields using intelligent pattern matching:

| Label Pattern | Field | Source |
|---|---|---|
| "First Name", "Given Name" | `first_name` | profile.json |
| "Last Name", "Surname" | `last_name` | profile.json |
| "Email", "E-mail" | `email` | profile.json |
| "Phone", "Mobile" | `phone` | profile.json |
| "LinkedIn" | `linkedin` | profile.json |
| "GitHub" | `github` | profile.json |
| "Years of Experience", "Total Experience" | `years_experience` | profile.json |
| "Notice Period" | `notice_period` | profile.json |
| "Current CTC" | `current_ctc` | profile.json |
| "Expected CTC", "Salary Expectation" | `expected_ctc` | profile.json |

## CAPTCHA Solving Methods

### Method 1: Automatic Checkbox Solving
For reCAPTCHA v2 and hCaptcha (Checkbox-based):
1. Locates the CAPTCHA checkbox within the iframe
2. Clicks the checkbox
3. Waits for automatic verification (typically 2-3 seconds)
4. Proceeds with form submission

### Method 2: Invisible Verification
For reCAPTCHA v3 (Invisible):
1. Detects the invisible reCAPTCHA script
2. Waits for automatic validation
3. Checks if the callback was triggered
4. Proceeds with form submission

### Method 3: Cloudflare Challenge
For Cloudflare Browser Check:
1. Detects the challenge iframe
2. Waits for browser-based verification
3. Automatically validated by browser behavior
4. Proceeds once verified

## Logging & Debugging

CAPTCHA solving attempts are logged in `data/server.log`:

```
2024-11-24 12:30:45 | captcha | info | Detected recaptcha_v2 - attempting to solve
2024-11-24 12:30:47 | captcha | info | Successfully solved recaptcha_v2
2024-11-24 12:30:50 | job_id | info | Clicking Submit button
```

## Failure Handling

If automatic CAPTCHA solving fails:

1. The job is marked with status **"Blocked"**
2. The job entry shows in **Red** on the dashboard
3. The application page remains open for manual CAPTCHA completion
4. You can retry the application after solving it manually
5. The form will be pre-filled with your profile data

## Performance Tips

1. **Keep the browser window visible** - CAPTCHAs are more likely to validate when the page is in focus
2. **Ensure stable internet connection** - Verification requires backend validation
3. **Fill profile.json completely** - More data means fewer fields need manual attention
4. **Set auto_submit to true** - Enables automatic submission after CAPTCHA solving

## Troubleshooting

### "CAPTCHA requires manual completion"
- The automatic solver failed or the CAPTCHA type is not supported
- Complete the CAPTCHA manually in the open browser tab
- The form will already be pre-filled with your data

### "Portal requires sign-in"
- Google, Microsoft, Amazon, Workday require manual authentication first
- The page opens in the automation browser; sign in once
- Retry the application

### Form fields not filled
- Check that `profile.json` has the required data
- Some fields require manual entry due to custom validation
- Job status shows as "Needs manual" with specific fields listed

## Technical Implementation

### Files Modified/Created

- `jobapp/applier.py` - Enhanced with CAPTCHA detection in `_check_blockers()`
- `jobapp/captcha.py` - New module with CAPTCHA solving functions
  - `detect_captcha()` - Identifies CAPTCHA type
  - `solve_recaptcha_v2()` - Solves checkbox CAPTCHAs
  - `solve_recaptcha_v3()` - Handles invisible CAPTCHAs
  - `solve_hcaptcha()` - Solves hCaptcha challenges
  - `solve_cloudflare_challenge()` - Handles Cloudflare verification

### Key Functions

```python
# Detect which type of CAPTCHA is present
captcha_type = captcha.detect_captcha(page)

# Attempt to solve any detected CAPTCHA
success = captcha.solve_captcha(page, captcha_type)
```

## Limitations

1. **Image-based CAPTCHAs** - Custom image challenges may require manual solving
2. **Audio CAPTCHAs** - Audio verification not supported
3. **High-difficulty CAPTCHAs** - Some advanced CAPTCHAs may fail
4. **API-based verification** - Requires Playwright and browser automation

## Future Enhancements

Potential improvements:
- Integration with CAPTCHA solving APIs (2Captcha, Anti-Captcha)
- Machine learning-based image recognition
- Audio CAPTCHA transcription
- Fingerprint evasion for better validation rates
- Proxy rotation for CAPTCHA success improvement

## Support

If you encounter CAPTCHA solving issues:

1. Check the logs in `data/server.log`
2. Verify your internet connection
3. Test with a manual application to ensure the CAPTCHA is solvable
4. Report specific CAPTCHA types that fail in the application feedback
