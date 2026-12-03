/**
  * Implements dismissable notifications.
  *
  * To use, insert an element (e.g. a button) with the class
  * `notification-dismiss` that is the direct child of the element that you
  * want to be dismissable. For example:
  *
  * <div class="notification">
  *   <button class="notification-dismiss">Go away</button>
  *   The parent .notification div will be hidden when the button is clicked.
  * </div>
  *
  * Focus that was in the hidden element moves to the last focusable element before
  * it, so a keyboard user carries on from where it was (design-system alerts.html,
  * "Put focus somewhere after a dismiss").
  */

var FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), ' +
    'select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

var focusable_before = function(elem) {
    var found = null;
    var all = document.querySelectorAll(FOCUSABLE);
    for (var i = 0; i < all.length; i++) {
        if (!(elem.compareDocumentPosition(all[i]) & Node.DOCUMENT_POSITION_PRECEDING)) break;
        if (!all[i].contains(elem) && all[i].getClientRects().length) found = all[i];
    }
    return found;
}

var dismiss_notification_factory = function(elem) {
    var dismiss_notification = function() {
        var notification = elem.parentElement;
        var had_focus = notification.contains(document.activeElement);
        notification.style.display = 'none';
        var before = had_focus && focusable_before(notification);
        if (before) before.focus();
    }
    return dismiss_notification;
}

window.addEventListener('DOMContentLoaded', function() {
    var elems = document.getElementsByClassName('notification-dismiss');
    for (i = 0; i < elems.length; i++) {
        elems[i].addEventListener('click', dismiss_notification_factory(elems[i]));
    }
});
