import '@testing-library/jest-dom/vitest'

// jsdom has no scrollIntoView. Forms call it a frame after a failed save, so without this the
// error can surface after the test has passed and fail the whole run.
if (typeof Element !== 'undefined' && !Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => {}
}
