# Mixam guide: from new account to finished narration

Mixam makes the audio using **your own free Kaggle account**. You set it up once. You do not need to install anything.

**You need:** an email address, a phone number that can receive SMS, and a quiet place to record.

## 1. Create your Mixam account
1. Press **Open studio**, then **Create account**.
2. Type your name.
3. Create a code of at least 8 characters. Keep it safe: you use it to sign in, and there is no reset yet.

If you already had a Mixam owner workspace, sign in with your existing code first. Mixam keeps that workspace and then asks you to choose an account name and a new code of at least 8 characters.

## 2. Create a Kaggle account
1. Go to https://www.kaggle.com and press **Register**.
2. Sign up with Google or email.
3. If Kaggle emails you a confirmation, open it and confirm.

## 3. Verify your phone number
Without this, Kaggle will not give you the GPU or internet access.
1. On Kaggle, press your picture (top right), then **Settings**.
2. Find **Phone verification**.
3. Choose your country and type your number. In international format, drop the first 0 (Nigeria: +234 803..., not +234 0803...).
4. Type the code Kaggle sends you by SMS.

No SMS? Check the number, wait a few minutes and try again. Internet-based (virtual) numbers are often refused. Use your own number, on one account only.

## 4. Get your Kaggle API token
1. Go to https://www.kaggle.com/settings/api (or **Settings**, then **API**).
2. Press **Generate New Token** and name it `Mixam`.
3. Copy the token straight away. It usually starts with `KGAT_`.

Treat it like a password: it gives access to your Kaggle account. Never post it or send it in a chat. Do not use "Legacy API Credentials".

## 5. Connect Kaggle to Mixam
1. In the studio, open **Connect your Kaggle account**.
2. Paste the token and press **Verify and connect**.
3. Check that the Kaggle username shown is yours.

## 6. Add your voice
1. Record or upload 2 to 30 seconds of clear speech: one person, no music, no echo. The file is PCM WAV.
2. Type **exactly** what is said, including repeated words.
3. Save the voice. Before generating, check the permission box. Only use your own voice, or one you have permission to use.

## 7. Write your script
Paste or type up to 12,000 characters. Use normal punctuation. Start with a short test.

## 8. Run the job
Press **Generate**. If Mixam starts it automatically, go to step 9. If Mixam asks you to start it:
1. Press **Open notebook**. It opens in Kaggle (sign in if asked).
2. If you see **Edit** or **Copy & Edit**, press it to open the editor.
3. In the right panel, open **Session options**.
4. Set **Accelerator** to **GPU T4 x2**.
5. Turn **Internet** on. If either choice is missing, go back to step 3 of this guide.
6. Press **Run All** at the top. Keep the tab open until the last cell finishes. Press it only once.
7. Go back to Mixam. The audio is sent there automatically.
8. Return to Kaggle and stop the session with the power button, or it keeps using your weekly hours.

## 9. Wait, listen and download
Mixam shows **Queued**, **Running**, then **Done**. Queues can be long when Kaggle is busy. When it is done, play it and download **WAV** or **MP3**.

## Your free Kaggle hours
Kaggle gives about 30 GPU hours a week, resetting Saturday at 00:00 UTC. Your exact figure is in Kaggle **Settings**. Always stop a live session when you finish.

## If something goes wrong
| Problem | What to do |
|---|---|
| No GPU or Internet option | Verify your phone number (step 3) |
| Token rejected | Generate a new token and connect again |
| Stuck on Queued | Kaggle is busy. Wait, or cancel in Kaggle and try later |
| Job failed | In Kaggle, open the notebook's **Logs** and read the last error |
| Run finished but no audio in Mixam | Download the WAV from the notebook output and upload it in Mixam |
| No hours left | Wait for the Saturday reset |
| Voice sounds wrong | Use a cleaner sample and check the transcript matches |

## Your privacy and Kaggle's rules
You can remove your token from Mixam at any time, and delete it in Kaggle **Settings > API**.

Your jobs run under Kaggle's rules. Kaggle says its free computers are for machine learning and data science, and that other workloads may be stopped or lead to action on an account. Read Kaggle's current rules before you rely on it.
