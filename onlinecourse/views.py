from django.shortcuts import render, get_object_or_404, redirect
from django.http import HttpResponseRedirect
from django.contrib.auth.models import User
from django.contrib.auth import login, logout, authenticate
from django.urls import reverse
from django.views import generic
from django.contrib.auth.decorators import login_required
from django.db.models import Prefetch
import logging

from .models import Course, Enrollment, Question, Choice, Submission

logger = logging.getLogger(__name__)


def registration_request(request):
    context = {}
    if request.method == 'GET':
        return render(request, 'onlinecourse/user_registration_bootstrap.html', context)
    elif request.method == 'POST':
        username = request.POST['username']
        password = request.POST['psw']
        first_name = request.POST['firstname']
        last_name = request.POST['lastname']
        user_exist = User.objects.filter(username=username).exists()
        if not user_exist:
            user = User.objects.create_user(
                username=username,
                first_name=first_name,
                last_name=last_name,
                password=password
            )
            login(request, user)
            return redirect("onlinecourse:index")
        context['message'] = "User already exists."
        return render(request, 'onlinecourse/user_registration_bootstrap.html', context)


def login_request(request):
    context = {}
    if request.method == "POST":
        username = request.POST['username']
        password = request.POST['psw']
        user = authenticate(username=username, password=password)
        if user is not None:
            login(request, user)
            return redirect('onlinecourse:index')
        context['message'] = "Invalid username or password."
    return render(request, 'onlinecourse/user_login_bootstrap.html', context)


def logout_request(request):
    logout(request)
    return redirect('onlinecourse:index')


def check_if_enrolled(user, course):
    if not user.is_authenticated:
        return False
    return Enrollment.objects.filter(user=user, course=course).exists()


class CourseListView(generic.ListView):
    template_name = 'onlinecourse/course_list_bootstrap.html'
    context_object_name = 'course_list'

    def get_queryset(self):
        user = self.request.user
        courses = Course.objects.order_by('-total_enrollment')[:10]
        for course in courses:
            course.is_enrolled = check_if_enrolled(user, course)
        return courses


class CourseDetailView(generic.DetailView):
    model = Course
    template_name = 'onlinecourse/course_detail_bootstrap.html'


@login_required
def enroll(request, course_id):
    course = get_object_or_404(Course, pk=course_id)
    enrollment, created = Enrollment.objects.get_or_create(
        user=request.user,
        course=course,
        defaults={'mode': 'honor'}
    )
    if created:
        course.total_enrollment += 1
        course.save(update_fields=['total_enrollment'])
    return HttpResponseRedirect(
        reverse(viewname='onlinecourse:course_details', args=(course.id,))
    )


def extract_answers(request):
    """Return integer choice IDs submitted under fields named choice..."""
    submitted_answers = []
    for key, value in request.POST.items():
        if key.startswith('choice'):
            try:
                submitted_answers.append(int(value))
            except (TypeError, ValueError):
                logger.warning("Ignoring invalid submitted choice value: %r", value)
    return submitted_answers


@login_required
def submit(request, course_id):
    """Save a learner's selected answers and redirect to the exam result."""
    course = get_object_or_404(Course, pk=course_id)

    if request.method != 'POST':
        return HttpResponseRedirect(
            reverse('onlinecourse:course_details', args=(course.id,))
        )

    enrollment = get_object_or_404(
        Enrollment, user=request.user, course=course
    )
    submission = Submission.objects.create(enrollment=enrollment)

    # Only accept choices belonging to questions in this course.
    valid_choices = Choice.objects.filter(
        id__in=extract_answers(request),
        question__course=course
    )
    submission.choices.set(valid_choices)

    return redirect(
        'onlinecourse:show_exam_result',
        course_id=course.id,
        submission_id=submission.id
    )


@login_required
def show_exam_result(request, course_id, submission_id):
    """Calculate the exam percentage and provide per-question feedback."""
    course = get_object_or_404(Course, pk=course_id)
    submission = get_object_or_404(
        Submission,
        pk=submission_id,
        enrollment__course=course,
        enrollment__user=request.user
    )

    selected_ids = set(
        submission.choices.values_list('id', flat=True)
    )
    questions = Question.objects.filter(course=course).prefetch_related(
        'choice_set'
    )

    total_points = 0.0
    earned_points = 0.0
    question_results = []

    for question in questions:
        choices = list(question.choice_set.all())
        correct_ids = {
            choice.id for choice in choices if choice.is_correct
        }
        question_selected_ids = {
            choice.id for choice in choices if choice.id in selected_ids
        }
        is_correct = bool(correct_ids) and question_selected_ids == correct_ids

        total_points += question.grade
        if is_correct:
            earned_points += question.grade

        question_results.append({
            'question': question,
            'choices': choices,
            'selected_choices': question_selected_ids,
            'is_correct': is_correct,
            'earned_grade': question.grade if is_correct else 0,
        })

    grade = (
        (earned_points / total_points) * 100
        if total_points > 0 else 0
    )

    context = {
        'course': course,
        'submission': submission,
        'grade': round(grade, 2),
        'question_results': question_results,
        'selected_ids': selected_ids,
    }
    return render(
        request,
        'onlinecourse/exam_result_bootstrap.html',
        context
    )
