# Front-page intro video

`intro.html` draws every frame of the 30-second animation on a canvas (`draw(t)`, t in seconds); the scene is an
invented example plot, not a real project. `render.js` films it with Playwright at 1920x1080, 30 fps, into `intro.mp4`.

    node render.js            # writes intro.mp4 here; copy it to ../../app/static/intro.mp4
