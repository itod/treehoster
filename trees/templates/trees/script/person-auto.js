const WS_PATTERN = /\s+/;
const PERSON_AUTO = [
{% for person in people %}
    ["{{person.title}}", "{{person.id}}"]{% if not forloop.last %},{% endif %}
{% endfor %}
];

window.addEventListener('load', function(event) {
    setUpPersonAuto();
});


function setUpPersonAuto() {
    var input = document.getElementById('id_relationship_membership_set-0-person');
    input.addEventListener('keyup', personChange);
}


function personChange(event) {
    var prefix = event.target.value.toLowerCase().replace(WS_PATTERN, '');
    if (!prefix.length) return;
    var matches = [];
    for (var i = 0; i < PERSON_AUTO.length; i++) {
        var pair = PERSON_AUTO[i];
        var name = pair[0].toLowerCase().replace(WS_PATTERN, '');
        if (name.startsWith(prefix)) {
            matches.push(pair);
        }
    }
    if (matches.length) {
        alert(matches);
    }
}