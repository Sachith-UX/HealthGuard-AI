# Put the project on GitHub

Do this from the unzipped `HealthGuard-AI` folder. Your health data is not in it, because the app stores that elsewhere.

## Once: set up Git

1. Create an account at https://github.com and install Git from https://git-scm.com/downloads.
2. Open a terminal and tell Git who you are:

```
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
```

## Create the repository

1. Open https://github.com/new
2. Repository name: `HealthGuard-AI`. Choose **Private** or **Public**.
3. Leave README, .gitignore and licence **unticked**, because the project already has them.
4. Choose **Create repository**.

## Upload the code

Replace `YOUR-USERNAME` with your GitHub name:

```
cd path/to/HealthGuard-AI
git init -b main
git add .
git commit -m "First version of HealthGuard AI"
git remote add origin https://github.com/YOUR-USERNAME/HealthGuard-AI.git
git push -u origin main
```

GitHub opens a browser window to sign in on the first push.

With the GitHub CLI (https://cli.github.com), these two commands replace the website steps and the last two lines above:

```
gh auth login
gh repo create HealthGuard-AI --private --source . --push
```

## After uploading

- Open the **Actions** tab. The tests run on Windows, macOS and Linux after each push. A green tick means they passed.
- Add topics such as `computer-vision`, `wellness` and `mediapipe` with the gear beside **About**.

## Save later changes

```
git add .
git commit -m "Say what you changed"
git push
```

## Publish a version

```
git tag v2.0.0
git push origin v2.0.0
```

Then on GitHub choose **Releases > Draft a new release**, pick `v2.0.0` and publish.
